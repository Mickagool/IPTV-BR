#!/usr/bin/env python3
"""Atualiza a seleção de TV e vídeo sob demanda. Usa Python 3.10+ e FFmpeg."""
import argparse, concurrent.futures, datetime, hashlib, html, ipaddress, json, os
import re, shutil, socket, subprocess, sys, threading, time, unicodedata
from pathlib import Path
from urllib.parse import urljoin, urlsplit, quote
from urllib.request import Request, HTTPRedirectHandler, build_opener
from urllib.error import HTTPError
from collections import defaultdict, Counter

ROOT = Path(__file__).resolve().parent
UA = "CaelTV/3.1 (verificacao de midia publica)"
def safe(u):
    p = urlsplit(u)
    # URLs internas de sublistas da Pluto podem ser bem maiores que o link inicial.
    # Nunca gravar essas URLs temporárias nos arquivos da TV.
    pluto=(p.hostname or '').endswith('.pluto.tv') or p.hostname=='pluto-br-ssiptv.bepigaucho.workers.dev'
    if len(u)>(16384 if pluto else 2900):raise ValueError('URL de mídia longa demais')
    if p.scheme != 'https':raise ValueError('mídia sem HTTPS')
    if (not p.hostname or (p.port not in (None,443) and (p.hostname,p.port) not in {("acesso.ecast.site",3675),("stream.ichibantv.com",3764),("stream.ichibansys.com",3764),("streaming.procergs.com.br",8443),("stream.amsolution.net.br",8443)})
        or p.username is not None or p.password is not None
        or not re.fullmatch(r'[a-z0-9.-]+[.][a-z]{2,40}',p.hostname)
        or re.search(r'[\x00-\x20\\|]',u) or p.hostname.endswith(('.local','.internal','.localhost'))):
        raise ValueError('endereço recusado')
    # Em conexão direta, rejeita destinos não públicos inclusive nos redirecionamentos.
    if not (os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")):
        for a in socket.getaddrinfo(p.hostname,443,type=socket.SOCK_STREAM):
            if not ipaddress.ip_address(a[4][0]).is_global:
                raise ValueError('destino local')
    return u
class Redirect(HTTPRedirectHandler):
    max_redirections = 5
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        return super().redirect_request(req,fp,code,msg,headers,safe(newurl))
limits = defaultdict(lambda:threading.BoundedSemaphore(4))
opener = build_opener(Redirect())
def fetch(url,limit=280000,interval=None):
    url=safe(url)
    h={'User-Agent':UA,'Accept-Encoding':'identity'}
    if urlsplit(url).hostname=='api.github.com':
        h['Accept']='application/vnd.github.raw+json'
    if interval: h['Range']='bytes='+interval
    with limits[urlsplit(url).hostname]:
        try:
            with opener.open(Request(url,headers=h),timeout=12) as r:
                if interval and not interval.startswith("0-") and r.status!=206:
                    raise ValueError("servidor sem busca")
                data=r.read(limit)
                return data,r.geturl(),r.headers.get('Content-Range','')
        except HTTPError as e:
            if e.code==416 and interval and interval.startswith('0-'):
                with opener.open(Request(url,headers={'User-Agent':UA}),timeout=12) as r:
                    return r.read(limit),r.geturl(),''
            raise
def attr(s,k):
    m=re.search(r'(?:^|[:,\s])'+re.escape(k)+r'=(?:"([^"]*)"|([^,\s]*))',s,re.I)
    return (m.group(1) or m.group(2) or '') if m else ''
def manifest(u):
    b,u,_=fetch(u,4_000_001)
    if len(b)>4_000_000:raise ValueError('manifesto HLS muito grande')
    s=b.decode('utf-8-sig','replace').strip()
    if not s.startswith('#EXTM3U') or '#EXT-X-' not in s: raise ValueError("resposta sem HLS")
    if re.search(r'#EXT-X-(?:SESSION-)?KEY:(?!METHOD=NONE)',s):
        raise ValueError('mídia protegida')
    return u,[x.strip() for x in s.splitlines() if x.strip()]
def choose(url):
    aud=''
    for i in range(3):
        url,lines=manifest(url)
        variants=[]
        for j,l in enumerate(lines[:-1]):
            if not l.startswith('#EXT-X-STREAM-INF:'): continue
            res=attr(l,'RESOLUTION')
            if not res and not re.search('avc|hev|hvc|vp09|av01',attr(l,'CODECS')) and attr(l,'CODECS'):continue
            ht=int(res.split('x')[-1]) if 'x' in res else 480
            variants.append((abs(ht-1080),-int(attr(l,'BANDWIDTH') or 0),j))
        if not variants:return url,lines,aud
        _,_,j=min(variants)
        group=attr(lines[j],'AUDIO')
        if group:
            tracks=[l for l in lines if l.startswith('#EXT-X-MEDIA:') and attr(l,'TYPE')=='AUDIO' and attr(l,'GROUP-ID')==group and attr(l,'URI')]
            if tracks:
                tr=min(tracks,key=lambda l:(not attr(l,'LANGUAGE').lower().startswith('pt'),attr(l,'DEFAULT')!='YES'))
                aud=urljoin(url,attr(tr,'URI'))
        url=urljoin(url, next(x for x in lines[j+1:] if not x.startswith('#')))
    raise ValueError('muitas variantes')
def part(base,lines,size,offset=-2,allow_vod=False):
    if '#EXT-X-ENDLIST' in lines and not allow_vod: raise ValueError('transmissão encerrada')
    if any(x.startswith('#EXT-X-BYTERANGE:') for x in lines):raise ValueError('HLS por intervalos')
    segs=[x for x in lines if not x.startswith('#')]
    if len(segs)<1 or not any(l.startswith('#EXTINF:') for l in lines):raise ValueError('sem segmentos')
    link=urljoin(base,segs[max(-len(segs),offset)])
    init=next((attr(l,'URI') for l in lines if l.startswith('#EXT-X-MAP:')),None)
    ts=time.monotonic()
    data,_,_=fetch(link,size,'0-'+str(size-1))
    secs=round(time.monotonic()-ts,2)
    if init:data=fetch(urljoin(base,init),240000)[0]+data
    if len(data)<1500:raise ValueError('segmento muito curto')
    return data,secs
def inspect_media(data,audio_only=False):
    if data[0]==71 and data[188]==71:fmt='mpegts'
    elif data[4:8] in (b'ftyp',b'styp',b'moov',b'moof',b'free'):fmt='mov'
    elif audio_only:fmt='aac'
    else:raise ValueError('formato de segmento desconhecido')
    inp=['-v','error','-protocol_whitelist','pipe','-threads','1','-f',fmt,'-i','pipe:0']
    def run(c):
        return subprocess.run(c,input=data,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=8).stdout
    probe=run(['ffprobe',*inp,'-show_entries','stream=codec_type,codec_name,width,height,sample_rate,channels','-of','json'])
    streams=json.loads(probe).get('streams',[])
    audio=next((s.get('codec_name') for s in streams if s.get('codec_type')=='audio' and s.get('channels') and int(s.get('sample_rate') or 0)>0),'')
    if audio_only:return audio
    v=next((s for s in streams if s.get('codec_type')=='video' and s.get('height')),None)
    if not v or not 0<v['width']<=4096 or v['height']>2304:raise ValueError('sem vídeo compatível')
    raw=run(['ffmpeg',*inp,'-map','0:v:0','-an','-sn','-dn','-vf','scale=64:36:flags=fast_bilinear,format=gray','-frames:v','6','-threads','1','-f','rawvideo','pipe:1'])
    frames=[raw[i:i+2304] for i in range(0,len(raw),2304) if len(raw[i:i+2304])==2304]
    if len(frames)<2:raise ValueError('sem quadros decodificáveis')
    if max(max(x)-min(x) for x in frames)<12 or max(sum(i>22 for i in x) for x in frames)<24:
        raise ValueError('amostra escura ou uniforme')
    return dict(video=v['codec_name'],height=v['height'],width=v['width'],audio=audio,frames=len(frames),sample=hashlib.sha256(frames[-1]).hexdigest()[:24])
def live(url):
    base,lines,aud=choose(url)
    data,s=part(base,lines,524288)
    x=inspect_media(data)
    if not x['audio'] and aud:
        a,l=manifest(aud)
        x['audio']=inspect_media(part(a,l,131072)[0],True)
    if not x['audio']:raise ValueError('áudio não detectado')
    x.update(segment_s=s,seq=next((l.split(':',1)[1] for l in lines if l.startswith('#EXT-X-MEDIA-SEQUENCE:')),''))
    return x
def test(one):
    u=one['url']
    ts=time.monotonic()
    try:
        info=vod(u) if one.get('vod') else live(u)
        info['ok']=True
    except HTTPError as e:info=dict(ok=False,error='HTTP '+str(e.code))
    except ValueError as e:info=dict(ok=False,error=str(e)[:75] if type(e)==ValueError and len(e.args)==1 and not re.search('http|[\\/]',str(e)) else 'formato inválido')
    except Exception as e:info=dict(ok=False,error=type(e).__name__)
    info['elapsed']=round(time.monotonic()-ts,2)
    info['utc']=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')
    return dict(one,**info)

def vod(url):
    if urlsplit(url).path.lower().endswith('.m3u8'):
        base,lines,aud=choose(url)
        # Evita analisar só a tela preta inicial de um longa.
        count=sum(1 for l in lines if l.startswith('#EXTINF:'))
        offset=count//4
        data,secs=part(base,lines,1048576,offset=offset,allow_vod=True)
        info=inspect_media(data)
        if not info['audio'] and aud:
            a,l=manifest(aud)
            audio_pos=sum(1 for line in l if line.startswith('#EXTINF:'))//4
            info['audio']=inspect_media(part(a,l,262144,offset=audio_pos,allow_vod=True)[0],True)
        if not info['audio']:raise ValueError('áudio não detectado')
        info['duration']=int(sum(float(l.split(':',1)[1].split(',')[0]) for l in lines if l.startswith('#EXTINF:')))
        if info['duration']<60:raise ValueError('vídeo sob demanda muito curto')
        return info
    """Lê só o índice e um trecho inicial do MP4, inclusive quando o índice fica no fim."""
    import tempfile
    n=700_000 if urlsplit(url).hostname=="media.bcc.org.br" else 1_600_000
    data,final,cr=fetch(url,n,'0-'+str(n-1))
    if data[4:8]!=b'ftyp' or not cr or '/' not in cr:
        raise ValueError('MP4 sem suporte a busca')
    total=int(cr.split('/')[-1])
    if not 20000<total<6_000_000_000: raise ValueError('tamanho de vídeo inválido')
    with tempfile.TemporaryDirectory() as d:
        fn=Path(d)/'amostra.mp4'
        with fn.open('w+b') as f:
            f.write(data)
            if b'moov' not in data and total>n:
                # Os índices de longas-metragens podem passar de 5 MB.
                pos=0
                for _ in range(12):
                    if pos+16>len(data):break
                    size=int.from_bytes(data[pos:pos+4],"big")
                    if size==1:size=int.from_bytes(data[pos+8:pos+16],"big")
                    if size<8 or size>total-pos:break
                    pos+=size
                sz=min(10_000_000,total,max(16384,total-pos))
                b,_,tail=fetch(url,sz,f'{total-sz}-{total-1}')
                if b'moov' not in b or not tail.startswith(f'bytes {total-sz}-'):
                    raise ValueError('índice do MP4 ausente')
                f.seek(total-sz)
                f.write(b)
            elif b'mdat' not in data:
                p=data.index(b'moov')
                sz=min(int.from_bytes(data[p-4:p],'big')+p+1300000,5000000,total)
                if sz>n:
                    b,_,tail=fetch(url,sz-n,f'{n}-{sz-1}')
                    if not tail.startswith(f'bytes {n}-'):raise ValueError('intervalo inválido')
                    f.write(b)
        args=['-v','error','-protocol_whitelist','file','-threads','1','-f','mov','-i',str(fn)]
        def run(c):
            return subprocess.run(c,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=7).stdout
        meta=json.loads(run(['ffprobe',*args,'-show_entries','stream=codec_type,codec_name,channels,width,height:format=duration','-of','json']))
        av=meta.get('streams',[])
        v=next((s for s in av if s.get('codec_type')=='video' and s.get('height')),None)
        a=next((s for s in av if s.get('codec_type')=='audio' and s.get('channels')),None)
        dur=int(float(meta.get('format',{}).get('duration') or 0))
        if not v or not a or dur<60 or v['width']>4096 or v['height']>2304:raise ValueError('vídeo sob demanda incompleto')
        raw=run(['ffmpeg',*args,'-map','0:v:0','-an','-sn','-dn','-vf','scale=48:27:flags=fast_bilinear,format=gray','-frames:v','10','-threads','1','-f','rawvideo','pipe:1'])
        if len(raw)<2*48*27:raise ValueError('sem quadros no início do MP4')
        return dict(video=v['codec_name'],height=v['height'],width=v['width'],audio=a['codec_name'],frames=len(raw)//1296,duration=dur)

# As fontes abaixo são somente catálogos. Nenhum script remoto é executado.
def text_field(s):
    return ' '.join(html.unescape(str(s)).replace('"',"'").replace('|','-').split())[:155]

def norm(s):
    s=re.sub(r'\s*\((?:\d+p|BR|HD|SD)\)|\s*\[(?:geo-blocked|not 24/7)\]','',s,flags=re.I)
    s=re.sub(r'^\s*\d{3,5}\s+(?=\D)','',s)
    return re.sub('[^a-z0-9]+','',unicodedata.normalize('NFKD',s).encode('ascii','ignore').decode().lower())

def clear_url(u):
    # Ignora parâmetros de publicidade que ainda sejam modelos não preenchidos.
    u=html.unescape(u).strip().split('#',1)[0]
    # Alguns catálogos trazem espaços, acentos ou fragmentos para o próprio aplicativo.
    try:
        p=urlsplit(u)
        if not p.hostname or p.username is not None or p.password is not None:return ''
        if re.search(r'[\x00-\x1f\\|]',u):return ''
        u=quote(u,safe=":/?&=,+@!$'()*-._~%;[]{}")
    except ValueError:
        return ''
    if '?' in u:
        base,qs=u.split('?',1)
        if re.search(r'\[|\{|%7b|%5b',qs,re.I):
            keep=[a for a in qs.split('&') if a and not re.search(r'\[|\{|%7b|%5b',a,re.I) and not a.endswith('=')]
            u=base+('?'+'&'.join(keep) if keep else '')
    if re.search(r'(?i)(?:[?&](?:token|jwt|session|auth|signature|key|username|password|access_token|expires|hdnea|hdnts|x-amz-[^=]*)=|://[^/]+@|/cl/|jmp2\.uk|[{}\[\]])',u):return ''
    if not u.startswith('https://') or re.search(r'[\x00-\x20\\|]',u) or not re.search(r'(?i)[.](m3u8|mp4)(?:\?|$)',u):return ''
    return u

def catalog_details(data,base):
    if not data.lstrip().startswith('#EXTM3U') or re.search(r'^#EXT-X-(?:TARGETDURATION|STREAM-INF|MEDIA-SEQUENCE)',data,re.M):
        raise ValueError('esperava catálogo M3U de canais')
    meta=''
    for l in data.splitlines():
        l=l.strip()
        if l.startswith('#EXTINF:'):
            meta=l
        elif meta and l and not l.startswith('#'):
            m=re.match(r'^#EXTINF:(?:[^",]|"[^"]*")*,(.*)',meta)
            group=attr(meta,'group-title')
            original,meta=meta,''
            if not m: continue
            try:
                u=clear_url(urljoin(base,l))
            except ValueError:
                continue
            if u: yield m[1].strip(),u,group,original

def catalog_entries(data,base):
    for title,url,group,_ in catalog_details(data,base):
        yield title,url,group

def load_catalog(pair):
    label,url=pair
    try:
        try:
            b,base,_=fetch(url,80_000_001)
        except HTTPError as err:
            # Segunda rota oficial para o mesmo arquivo público e a mesma revisão.
            match=re.fullmatch(r'https://raw[.]githubusercontent[.]com/([a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+)/(?:refs/heads/)?(main|master)/([a-zA-Z0-9_.%/-]+)',url)
            if not match or err.code!=404 or '..' in match[3]:raise
            mirror=f'https://api.github.com/repos/{match[1]}/contents/{match[3]}?ref={match[2]}'
            b,_,_=fetch(mirror,80_000_001)
            base=url
        if len(b)>80_000_000:raise ValueError('catálogo grande demais')
        read=catalog_details if label.startswith(('vod_', 'cine_')) else catalog_entries
        rows=list(read(b.decode('utf-8-sig','replace'),base))
        print(f'{label} • {len(rows)} endereços compatíveis antes da seleção')
        return label,rows
    except Exception as e:
        reason=f'HTTP {e.code}' if isinstance(e,HTTPError) else type(e).__name__
        print(f'{label} • indisponível ({reason})')
        return label,[]

def config(txt):
    sources={};items=[];meta=None
    for i,line in enumerate(txt.splitlines(),1):
        line=line.strip()
        if not line:continue
        if line.startswith('#@'):
            meta=[a.strip() for a in line[2:].split('|')]
            continue
        if line.startswith('#'):continue
        if not line.startswith('https://') or re.search(r'(?i)://[^/]+@|[?&](?:password|username|token|jwt|auth|access_token|session)=',line):raise ValueError(f'Linha {i} sem HTTPS ou com credenciais')
        if not meta:
            if re.search(r'(?i)\.m3u8?(?:[?]|$)',line):
                sources[f'extra{len(sources)}']=line
            else:raise ValueError(f'Linha {i} sem categoria')
        elif meta[0]=='LISTA' and len(meta)>=2:
            sources[meta[1]]=line
        elif meta[0] in ('TV','VOD') and len(meta)>=5:
            tipo,grp,nome,src,ref=meta[:5]
            url=clear_url(line)
            if not url:raise ValueError(f'Linha {i} inválida ou temporária')
            item=dict(name=nome,group=grp,src=src,url=url,ref=ref,vod=tipo=='VOD')
            if tipo=='VOD' and len(meta)>5:item.update(duration=int(meta[5]))
            items.append(item)
        else:raise ValueError(f'Confira a marcação antes da linha {i}')
        meta=None
    if meta:raise ValueError('Última marcação sem URL')
    return sources,items

def category(title, group, origin='', url=''):
    t=norm(title)
    g=norm(group)
    if origin.startswith('extra_movies'):return '04 • Filmes'
    if origin.startswith('extra_series'):return '05 • Séries'
    if origin in ('pe','surubim') or 'pernambuco' in g:
        return '02 • Pernambuco'
    if any(t.startswith(k) for k in ('globo','sbt','record','band','redetv','tvcultura','tvbrasil','gazeta')):
        return '01 • TV aberta'
    for keys,label in [
        (('anime','animacao','cartoon','kids','infantil'),'06 • Animes e infantil'),
        (('movie','filme','cinema'),'04 • Filmes'),
        (('series','serie','sitcom'),'05 • Séries'),
        (('sport','esporte'),'07 • Esportes'),
        (('news','noticia','jornalismo'),'08 • Notícias'),
        (('document','nature','educa'),'09 • Documentários e educação'),
        (('music','musica'),'10 • Música'),
        (('relig','faith'),'11 • Religiosos'),
        (('general','regional','local','aberta'),'03 • TV regional')]:
        if any(k in g for k in keys):return label
    return '12 • Entretenimento e outros'

def channel_order(x):
    t=norm(x['name'])
    g=x['group']
    if not x.get('vod') and any(t.startswith(k) for k in ('globo','sbt','record','band','redetv','tvcultura','tvbrasil')):
        rank=next(i for i,k in enumerate(('globo','sbt','record','band','redetv','tvcultura','tvbrasil')) if t.startswith(k))
        return (0,rank,t)
    return (1,g,t)

def expand(items,catalogs):
    """Aceita mudanças de caminho no mesmo host e conserva os links testados como reserva."""
    rows=defaultdict(list)
    for origin,listed in catalogs.items():
        for title,url,group in listed:
            rows[origin,norm(title)].append(url)
    chosen=[];seen=set()
    for item in items:
        if not item.get('vod'):
            for u in rows[item['src'],norm(item['ref'])]:
                if (u!=item['url'] and u not in seen and urlsplit(u).netloc==urlsplit(item['url']).netloc
                        and urlsplit(u).path.endswith('.m3u8') and not re.search('(?i)(:h265|_h265|alt[.-])',u)):
                    seen.add(u);chosen.append(dict(item,url=u));break
        if item['url'] not in seen:
            seen.add(item['url']);chosen.append(item)
    # Fontes extras são opcionais e entram somente se adicionadas pelo dono do arquivo.
    for origin,listed in catalogs.items():
        if not (origin.startswith('extra') or origin in {'plutobr','pe','surubim','plutoalt','publicdomain','iptvcom','iptvlegal','rw1986'}):continue
        added=0
        for title,url,grp in listed:
            if url in seen or not title:continue
            if added>=2000:break
            seen.add(url);added+=1
            chosen.append(dict(name=text_field(title),group=category(title,grp,origin,url),src=origin,
                               url=url,ref=title,vod=urlsplit(url).path.lower().endswith('.mp4') or ((origin=='publicdomain' or origin.startswith(('extra_movies','extra_series'))) and urlsplit(url).path.lower().endswith('.m3u8'))))
    return chosen

def discover_vod(items):
    """Lê destaques publicados pela TV Câmara e filtra pelos players MP4 da própria emissora."""
    shows=['https://www.camara.leg.br/tv/1023110-caleidoscopio',
           'https://www.camara.leg.br/tv/148-brasilidade',
           'https://www.camara.leg.br/tv/documentarios/']
    known={x['url'] for x in items}
    def get_page(u):
        try:
            data,_,_=fetch(u,650000)
            return data.decode('utf-8','replace')
        except Exception:return ''
    fresh=[]
    for u in shows:
        p=get_page(u)
        if not p:continue
        url=re.search(r'<source\s+src="(https://imagem\.camara\.gov\.br/internet/midias/[^"]+\.mp4)"',p,re.I)
        name=re.search(r'<h3 class="g-artigo__titulo">([^<]+)</h3>',p)
        if not url or not name:continue
        name=text_field(name[1])
        url=quote(html.unescape(url[1]),safe=':/%')
        if url in known or not clear_url(url):continue
        known.add(url)
        group=('16 • VOD • Documentários' if u.endswith('/documentarios/') else '15 • VOD • Séries documentais')
        fresh.append(dict(vod=True,name=name,group=group,url=url,ref=u,src='tvca'))
    return fresh

def render(rows,start=1):
    lines=['#EXTM3U']
    for n,item in enumerate(rows,start):
        title=text_field(item['name'])
        grp=text_field(item['group'])
        dur=int(item.get('duration',0) or 0) if item.get('vod') else -1
        tail=''
        if item.get('height'):tail+=f' tvg-quality="{item["height"]}p"'
        if item.get('logo'):tail+=f' tvg-logo="{item["logo"]}"'
        if item.get('vod'):tail+=' content-type="video"'
        lines.extend([f'#EXTINF:{dur} tvg-name="{title}" tvg-chno="{n}" group-title="{grp}"{tail},{title}',item['url']])
    return '\n'.join(lines)+'\n'

def select(rows):
    seen=set();names=set();out=[]
    for x in rows:
        if not x.get('ok'):continue
        key=(bool(x.get('vod')),norm(x['name']))
        if not key[1] or x['url'] in seen or key in names:continue
        out.append(x);seen.add(x['url']);names.add(key)
    return sorted(out,key=channel_order)

def write_safe(path,data):
    tmp=path.with_suffix(path.suffix+'.tmp')
    tmp.write_text(data,encoding='utf-8')
    os.replace(tmp,path)

def accept(new,old):
    def live_count(playlist):
        return len(re.findall(r'^#EXTINF:-1[ ,]',playlist,re.M))
    # Verifica a lista que de fato será publicada, incluindo os canais preservados.
    return bool(new) and new.count('#EXTINF:')>=old.count('#EXTINF:')*.75 and live_count(new)>=live_count(old)*.75

def confirmed(a,b):
    if not (a.get('ok') and b.get('ok')):return False
    if a.get('vod'):return True
    return a['sample']!=b['sample'] and (not a['seq'] or not b['seq'] or a['seq']!=b['seq'])

def recheck_movie(x):
    # O vídeo completo já foi amostrado na curadoria. Nas rodadas de manutenção,
    # testa os primeiros bytes e o suporte a busca, sem baixar outra vez todo o índice.
    if not x.get('duration') or urlsplit(x['url']).path.lower().endswith('.m3u8'):return test(x)
    try:
        data,_,cr=fetch(x['url'],16384,'0-16383')
        if data[4:8]==b'ftyp' and cr.startswith('bytes 0-') and int(cr.split('/')[-1])>100000:
            return dict(x,ok=True)
    except Exception:pass
    return dict(x,ok=False,error='MP4 sem resposta válida')

def check_set(items,workers):
    videos=[x for x in items if x.get('vod')]
    streams=[x for x in items if not x.get('vod')]
    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        first=list(pool.map(test,streams))
        print(f'Primeira rodada de TV concluída • {len(streams)} canais e reservas')
        last=time.monotonic()
        good1=[x for x,a in zip(streams,first) if a['ok']]
        movies=list(pool.map(recheck_movie,videos))
        print(f'Rodada de VOD concluída • {len(movies)} vídeos')
        if good1:
            time.sleep(max(0,16-(time.monotonic()-last)))
        second={x['url']:x for x in pool.map(test,good1)}
    good=[];fails=Counter()
    for a in first:
        b=second.get(a['url'],{})
        if confirmed(a,b):good.append(b)
        else:fails[a.get('error') or b.get('error') or 'sem mudança entre amostras']+=1
    for x in movies:
        if x['ok']:good.append(x)
        else:fails[x['error']]+=1
    for origin in sorted({v['src'] for v in videos if v['src'].startswith('vod_')}):
        tested=[v for v in movies if v['src']==origin]
        passed=[v for v in tested if v['ok']]
        heights=Counter(v.get('height',0) for v in passed)
        errors=Counter(v.get('error') for v in tested if not v['ok'])
        print(f'{origin} • mídia {len(passed)}/{len(tested)}, alturas {dict(heights)}, falhas {dict(errors)}')
    print(f'TV com duas amostras válidas • {len(good)-sum(x["ok"] for x in movies)}/{len(streams)}')
    print(f'Vídeos sob demanda • {sum(x["ok"] for x in movies)}/{len(movies)}')
    for k,v in fails.most_common():print('  ',k,v)
    return select(good)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workers',type=int,default=8)
    p.add_argument('--check-config',action='store_true',help='Confere o TXT sem usar a rede')
    p.add_argument('--dry-run',action='store_true',help='Testa sem sobrescrever a lista')
    p.add_argument('--limit',type=int,default=0,help='Testa somente os primeiros N itens, sem publicar')
    o=p.parse_args()
    sources,items=config((ROOT/'sources.txt').read_text(encoding='utf-8-sig'))
    print(f'{len(sources)} catálogos, {len(items)} endereços na seleção, incluindo reservas.')
    if o.check_config:return
    if not all(shutil.which(x) for x in ('ffmpeg','ffprobe')):raise SystemExit('Instale ffmpeg com ffprobe.')
    import cinema
    slot=int(time.time()//21600)
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        catalogs=dict(pool.map(load_catalog,sources.items()))
    index=cinema.build(ROOT,catalogs,items)
    standard={k:v for k,v in catalogs.items() if not k.startswith(('vod_', 'cine_'))}
    choices=expand(items,standard)
    # A curadoria fixa é conferida integralmente. Fontes muito grandes são
    # percorridas em rodízio para não estourar o tempo limite do agendador.
    fixed={v['src'] for v in items} | {'pe','surubim'}
    priority=[v for v in choices if v['src'] in fixed]
    external=defaultdict(list)
    for v in choices:
        if v['src'] not in fixed:external[v['src']].append(v)
    priority.extend(cinema.live_candidates(catalogs))
    priority.extend(cinema.sample(index,slot))
    # O envio de código prioriza os catálogos brasileiros e a grade fixa.
    # A busca mais demorada nos acervos secundários roda também a cada seis horas.
    if os.environ.get('GITHUB_EVENT_NAME')!='push':
        for group in external.values():
            priority.extend(cinema.rotation(group,slot,20))
    if not o.limit and any(x['src']=='tvca' for x in items):
        priority.extend(discover_vod(priority))
    by_url={}
    for x in priority:by_url.setdefault(x['url'],x)
    choices=list(by_url.values())
    if o.limit:choices=choices[:max(1,o.limit)]
    rows=check_set(choices,min(max(o.workers,1),16))
    print(f'Seleção sem duplicatas • {len(rows)}')
    if o.dry_run or o.limit:
        print('Teste concluído. Nenhuma alteração no arquivo.');return
    cinema.save_indexes(ROOT,index)
    if not rows:raise SystemExit('Sem amostras válidas. Listas anteriores preservadas.')
    verified=cinema.checked(rows)
    cinema.save_hd(ROOT,index,choices,verified,datetime.datetime.now(datetime.timezone.utc).date())
    if verified:
        write_safe(ROOT/'testados.m3u',render(verified))
        print(f'testados.m3u • {len(verified)} com áudio e vídeo, {sum(v["height"]>=720 for v in verified)} em HD ou superior')
    dest=ROOT/'playlist.m3u'
    old=dest.read_text(encoding='utf-8-sig') if dest.exists() else ''
    if not old:
        write_safe(dest,render(rows))
    elif old:
        # Não substituir a programação inteira por uma amostra rotativa.
        fixed_rows=[v for v in rows if v['src'] in fixed or v['src'].startswith('cine_')]
        merged=cinema.extend_main(old,fixed_rows+verified)
        if accept(merged,old):
            write_safe(dest,merged)
        else:
            print('Queda grande na disponibilidade. Grade anterior preservada.')
    print('Atualizado',dest.name)

if __name__=='__main__':main()
