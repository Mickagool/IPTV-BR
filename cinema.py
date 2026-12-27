"""Gera índices de VOD. A lista principal recebe só vídeos com amostra válida."""
from collections import defaultdict
from datetime import date
import re
from urllib.parse import urlsplit
import update as media

FILES = ('filmes.m3u', 'series.m3u')
RUNTIME = ('vod_runtime', 'vod_runtime_alt', 'vod_runtime_br')
PLUTO = 'vod_pluto'
GENRES = {'Acao':'Ação', 'Animacao':'Animação', 'Comedia':'Comédia', 'Documentario':'Documentário',
          'Familia':'Família', 'Historia':'História', 'Sci-Fi & Fantasy':'Ficção científica e fantasia'}
EP = re.compile(r'\b(?:S(\d{1,3})\s*)?E(\d{1,4})\b', re.I)
PRIORITY = ('Novidades Na Pluto','Em Destaque','Top 10 Filmes','Filmes Nacionais',
            'Cine Anime','Cine Ação','Cine Suspense','Cine Terror','Ficção Científica')
EXCLUDE = {'Música Sertaneja','Mais MTV','Séries Drama','Coleção Patati Patatá','Júnior','Canal UOL'}
ARCHIVE = ('vod_classicos','vod_mundo_filmes','vod_mundo_series','vod_mundo_animacao')


# Evita separar o mesmo gênero em várias seções só porque a origem mudou.
GENRE_GROUPS = {
    '06 • Ação': ('Ação','Cine Ação','Estrelas de Ação','Adrenalina Pura TV'),
    '07 • Suspense': ('Suspense','Cine Suspense'),
    '08 • Terror': ('Cine Terror','Terror','Cine Terror Trash','Clássicos do Terror'),
    '09 • Ficção científica': ('Ficção Científica','Sci-Fi & Fantasy','Ficção científica e fantasia'),
    '10 • Aventura': ('Aventura','Filmes Aventura'),
    '11 • Comédia': ('Comédia','Cine Comédia'),
    '12 • Crime e investigação': ('Crime','Cine Crime','Investigação'),
    '13 • Drama': ('Drama','Cine Drama'),
    '14 • Animação e família': ('Cine Família','Família','Infantil','Cineminha','Animação'),
    '15 • Romance': ('Cine Romance','Cine Comédia Romântica','Romance'),
    '16 • Faroeste': ('Cine Bang Bang','Faroeste'),
    '17 • Guerra e história': ('Dramas de Guerra','Guerra','História'),
    '18 • Documentários': ('Documentários','Documentário','Smithsonian','Natureza','Mundo Animal','Esportes'),
    '19 • Clássicos': ('Cine Clássicos','Era de Ouro do Cinema','Charlie Chaplin'),
}
BY_GENRE = {genre:key for key,genres in GENRE_GROUPS.items() for genre in genres}
CLASSICS = {
    'ACAO & AVENTURA':'Aventura e ação', 'AVENTURA & ACAO':'Aventura e ação',
    'ANIMACAO & FICCAO HD':'Animação e ficção', 'ANIMACAO CLASSICA':'Animação',
    'AVENTURA CLASSICA':'Aventura', 'CLASSICOS':'Clássicos',
    'CLASSICOS & COMEDIA':'Comédia', 'COMEDIA':'Comédia', 'COMEDIA CLASSICA':'Comédia',
    'DOCUMENTARIOS':'Documentário', 'DRAMA CLASSICO':'Drama', 'FAROESTE CLASSICO':'Faroeste',
    'FICCAO CLASSICA':'Ficção científica', 'INVESTIGACAO':'Investigação',
    'MISTERIO CLASSICO':'Mistério', 'TERROR & SUSPENSE':'Terror e suspense',
}


def accepted(src, url):
    host = urlsplit(url).hostname
    if src in RUNTIME:
        return host == 'cfvod.kaltura.com' and '/playManifest/entryId/' in url and urlsplit(url).path.endswith('.m3u8')
    if src == PLUTO:
        return host == 'pluto-br-ssiptv.bepigaucho.workers.dev' and bool(re.fullmatch(r'/play/[0-9a-f]{24}\.m3u8',urlsplit(url).path))
    return src in ARCHIVE and host == 'archive.org' and urlsplit(url).path.startswith('/download/') and urlsplit(url).path.lower().endswith('.mp4')


def art(meta):
    url = media.attr(meta,'tvg-logo')
    if not re.fullmatch(r'https://[a-zA-Z0-9.-]+/[^"\s<>|]{1,500}',url):
        return ''
    host = urlsplit(url).hostname
    if host not in ('archive.org','images.pluto.tv','cfvod.kaltura.com') and not host.endswith(('.archive.org','.static-ottera.com')):
        return ''
    return url.split('?')[0] if host != 'images.pluto.tv' else url.split('?')[0]+'?w=480&h=270'


def make(src, entries):
    if src == PLUTO:
        ranks = {g:i for i,g in enumerate(PRIORITY)}
        entries = sorted(entries,key=lambda x:ranks.get(x[2],99))
    for name,url,group,meta in entries:
        if not name or not accepted(src,url) or not media.norm(name):
            continue
        name = media.text_field(name)
        if re.search(r'\b(?:trailer[s]?|teaser|sample|preview)\b',name,re.I):
            continue
        series = False
        if src in RUNTIME:
            parts = group.split(' • ')
            if media.norm(parts[0]) not in ('series','filmes'):continue
            series = media.norm(parts[0]) == 'series'
            genre = parts[-1]
            if series:
                group = 'Séries • '+genre
                name = EP.sub(lambda m:f'S{int(m[1] or 1):02}E{int(m[2]):02}',name,count=1)
            elif src in RUNTIME[:2]:
                group = '01 • Seleção Runtime'
            else:
                genre = GENRES.get(genre,genre)
                group = BY_GENRE.get(genre,'Runtime • '+genre)
        elif src == PLUTO:
            if group in EXCLUDE:continue
            group = {'Novidades Na Pluto':'02 • Novidades na Pluto', 'Em Destaque':'03 • Destaques da Pluto',
                     'Top 10 Filmes':'03 • Destaques da Pluto', 'Filmes Nacionais':'04 • Filmes nacionais',
                     'Cine Anime':'05 • Filmes de anime'}.get(group,BY_GENRE.get(group,'Pluto • '+group))
        elif src in ARCHIVE:
            if 'cinejornais' in group.lower() or 'Game Shows e Variedades' in group:continue
            episodic = bool(re.search(r'\bS\d+\s*E\d+\b',name,re.I))
            series = episodic or src in ('vod_mundo_series','vod_mundo_animacao') or media.norm(group).startswith('series')
            genre = re.split(r'\s+(?:\||-)\s+',group)[-1]
            if src == 'vod_mundo_animacao':genre = 'Animação'
            if src=='vod_mundo_filmes' and episodic:genre = 'Ficção científica'
            group = 'Acervo • '+CLASSICS.get(genre,genre)
            name = re.sub(r'(\(\d{4}\))(?: \1)+$',r'\1',name)
        else:
            continue
        duration = re.match(r'#EXTINF:(\d{1,6})\b',meta)
        yield dict(src=src, name=name, url=url, group=media.text_field(group), logo=art(meta),
                   vod=True, series=series, duration=int(duration[1]) if duration else 0)


def natural(item):
    group = item['group']
    name = item['name']
    rank = 0 if group[:1].isdigit() else 2 if group.startswith('Acervo') else 1
    # A ordenação alfabética simples colocaria E100 entre E10 e E11.
    return rank,group,re.sub(r'\d+',lambda m:m[0].zfill(6),media.norm(name))


def unique(items):
    seen, names = set(),set()
    for x in items:
        key = (x['series'],media.norm(x['name']))
        if x['url'] in seen or key in names:continue
        seen.add(x['url'])
        names.add(key)
        yield x


def load_previous(root):
    by_source = defaultdict(list)
    for i,filename in enumerate(FILES):
        path = root/filename
        if not path.exists():continue
        for title,url,group,meta in media.catalog_details(path.read_text(encoding='utf-8-sig'),''):
            src = media.attr(meta,'x-source')
            if accepted(src,url):
                dur = re.match(r'#EXTINF:(\d{1,6})\b',meta)
                by_source[src].append(dict(name=title,group=group,src=src,logo=art(meta),url=url,
                                           duration=int(dur[1]) if dur else 0,vod=True,series=bool(i)))
    return by_source


def build(root, feeds, items):
    previous = load_previous(root)
    all_items = []
    for src,entries in feeds.items():
        if not src.startswith('vod_'):continue
        rows = list(unique(make(src,entries)))
        old = previous[src]
        if old and len(rows) < 0.75 * len(old):
            print(f'{src} • queda de {len(old)} para {len(rows)}, mantendo o acervo anterior')
            rows = old
        all_items.extend(rows)
    for v in items:
        if v['group'].startswith(('13 •','14 •','15 •')) and v['vod']:
            series = v['group'].startswith('15 •')
            group = ('Séries • '+v['name'].split(' • ')[0]) if series else v['group'].split(' • ')[-1]
            all_items.append(dict(v,series=series,group=group))
    return sorted(unique(all_items),key=natural)


def render(items):
    lines = ['#EXTM3U']
    for i,x in enumerate(items,1):
        name = media.text_field(x['name'])
        kind = 'series' if x['series'] else 'movie'
        info = f'#EXTINF:{x["duration"]} content-type="video" tvg-type="{kind}" tvg-chno="{i}" tvg-name="{name}"'
        info += f' group-title="{media.text_field(x["group"])}" x-source="{x["src"]}"'
        if x.get('verified'):info+=f' tvg-quality="{x["height"]}p" x-checked="{x["verified"]}"'
        if x.get('logo'):info += f' tvg-logo="{x["logo"]}"'
        ep = EP.search(name) if x['series'] else None
        if ep and ep[1]:
            info += f' tvg-season="{int(ep[1])}" tvg-episode="{int(ep[2])}"'
        lines.extend((info+','+name,x['url']))
    return '\n'.join(lines)+'\n'


def save_indexes(root, items):
    for i,filename in enumerate(FILES):
        out = [v for v in items if v['series']==bool(i)]
        if out:
            media.write_safe(root/filename,render(out))
            print(f'{filename} • {len(out)} itens de catálogo')


def live_candidates(feeds):
    for src in ('cine_runtime','cine_tvplus'):
        for title,url,group,meta in feeds.get(src,[]):
            if not urlsplit(url).path.endswith('.m3u8'):continue
            if src=='cine_runtime':
                if not (title.startswith('Runtime') or title=='CinEspanto'):continue
                if group in ('Runtime Spain','Runtime') or 'Español' in title:continue
            elif group not in ('Filmes','Séries'):continue
            title = re.sub(r'^\d{3,5} | \(BR\)$| ao vivo grátis online.*','',title,flags=re.I)
            series = 'serie' in media.norm(title) or group=='Séries'
            yield dict(name=media.text_field(title),url=url,src=src,ref=title,vod=False,
                       group='04 • Séries e novelas ao vivo' if series else '03 • Filmes ao vivo')


def rotation(items, slot, size):
    if not items:return []
    start = (slot*size) % len(items)
    return (items[start:]+items[:start])[:size]


def sample(items,slot):
    """Distribui as sondagens entre gêneros, séries e provedores ao longo da semana."""
    pools = defaultdict(list)
    for v in items:
        if not v['src'].startswith('vod_'):continue
        if v['series'] and v['src'] in RUNTIME:bucket = 'episodes'
        elif v['src'] in ARCHIVE:bucket = 'archive'
        elif v['src'] == PLUTO:bucket = 'pluto'
        else:bucket = 'movies'
        pools[bucket].append(v)
    # Mantém sequências completas de séries curtas e gira blocos contíguos nas demais.
    blocks = [v for v in pools['episodes'] if v['group'] in ('Séries • Double Dragon','Séries • Blue Ridge: A Série')]
    return list(unique(pools['movies'][:5]+pools['pluto'][:5]+blocks+
                       rotation(pools['episodes'],slot,45)+rotation(pools['movies'],slot,35)+
                       rotation(pools['pluto'],slot,32)+rotation(pools['archive'],slot,12)))


def checked(rows):
    """Separa somente medições de mídia feitas nesta execução."""
    out = []
    for v in rows:
        if not v.get('height') or not v.get('audio') or not v.get('frames'):continue
        if v.get('vod'):
            if v['src'].startswith('vod_'):
                kind = 'Séries' if v['series'] else 'Filmes'
            elif v['src'].startswith(('extra_movies','extra_series')):
                kind = 'Séries' if v['src'].startswith('extra_series') else 'Filmes'
            else:continue
        elif v['group'].startswith(('03 • Filmes','04 • Séries','04 • Filmes','05 • Séries')):
            kind = 'Séries ao vivo' if 'Séries' in v['group'] else 'Filmes ao vivo'
        else:
            continue
        tier = '01 • Full HD ou superior' if v['height']>=1080 else '02 • HD' if v['height']>=720 else '03 • SD'
        out.append(dict(v,group=f'{tier} • {kind}'))
    return sorted(out,key=natural)


HD_FILES = ('filmes-hd.m3u','series-hd.m3u')


def save_hd(root,index,attempts,verified,today):
    """Guarda apenas VOD do índice com amostra HD nos últimos 14 dias."""
    current = {v['url']:v for v in index}
    checked_urls = {v['url'] for v in attempts}
    keep = {}
    for filename in HD_FILES:
        path = root/filename
        if not path.exists():continue
        for _,url,_,meta in media.catalog_details(path.read_text(encoding='utf-8-sig'),''):
            if url in checked_urls or url not in current:continue
            try:
                when=date.fromisoformat(media.attr(meta,'x-checked'))
                height=int(media.attr(meta,'tvg-quality').removesuffix('p'))
            except ValueError:continue
            if 0 <= (today-when).days < 14 and height >= 720:
                keep[url]=dict(current[url],height=height,verified=when.isoformat())
    for v in verified:
        url=v['url']
        if url in current and v.get('vod') and v.get('height',0)>=720 and v.get('audio') and v.get('frames'):
            keep[url]=dict(current[url],height=v['height'],verified=today.isoformat())
    for i,filename in enumerate(HD_FILES):
        out=sorted((v for v in keep.values() if v['series']==bool(i)),key=natural)
        if out:
            media.write_safe(root/filename,render(out))
            print(f'{filename} • {len(out)} títulos e episódios com amostra HD')
        elif (root/filename).exists():
            print(f'{filename} • sem novas confirmações, conservando a última seleção datada')


MARK = '# Seleção automática com amostra de mídia'
END = '# Fim da seleção automática'


def extend_main(old, rows):
    # O arquivo legado tem nomes, reservas e metadados definidos pelo usuário.
    prefix, marker, rest = old.partition(MARK+'\n')
    _, end, suffix = rest.partition(END+'\n')
    legacy = prefix+suffix if marker and end else old
    urls = {line for line in legacy.splitlines() if line.startswith(('https://','http://'))}
    titles = {media.norm(media.attr(line,'tvg-name') or line.split(',',1)[-1])
              for line in legacy.splitlines() if line.startswith('#EXTINF:')}
    additions = []
    for x in rows:
        key = media.norm(x['name'])
        if x['url'] in urls or key in titles:continue
        additions.append(x)
        titles.add(key)
        urls.add(x['url'])
    if not additions:return old
    body = media.render(additions,start=legacy.count('#EXTINF:')+1).split('\n',1)[1]
    return legacy.rstrip('\n')+'\n'+MARK+'\n'+body+END+'\n'
