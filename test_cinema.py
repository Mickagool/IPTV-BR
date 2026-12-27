import unittest
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory

import cinema as c
import update as m


class CinemaTest(unittest.TestCase):
    def episode(self, n):
        url=f'https://cfvod.kaltura.com/p/1/playManifest/entryId/{n}/a.m3u8'
        return (f'Exemplo E{n}',url,'Series • Drama • Exemplo', '#EXTINF:2400,Exemplo')

    def test_ordenacao_e_reserva(self):
        with TemporaryDirectory() as d:
            root=Path(d)
            feed={'vod_runtime_br':[self.episode(n) for n in [101,10,9,10]]}
            out=c.build(root,feed,[])
            self.assertEqual([v['name'] for v in out],['Exemplo S01E09','Exemplo S01E10','Exemplo S01E101'])
            self.assertTrue(all(v['series'] for v in out))
            c.save_indexes(root,out)
            self.assertEqual(out,c.build(root,{'vod_runtime_br':[]},[]))
            self.assertFalse((root/'filmes.m3u').exists())

    def test_sem_listas_embutidas(self):
        self.assertEqual(m.clear_url('https://archive.org/download/a/filme um.mp4#/movie/x'),'https://archive.org/download/a/filme%20um.mp4')
        for url in ['http://x.org/z.mp4','https://x.org/geral.m3u','https://x.org/a.m3u8?token=abc','https://a:b@x.org/a.mp4']:
            self.assertFalse(m.clear_url(url))
        self.assertFalse(c.accepted('vod_runtime','https://outro.example/a.m3u8'))
        with self.assertRaises(ValueError):
            list(m.catalog_details('#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXTINF:10,\n1.ts',''))

    def test_ativo_preservado(self):
        old='#EXTM3U\n#EXTINF:-1 tvg-name="SBT",SBT\nhttps://a.org/a.m3u8\n'
        v=list(c.make('vod_runtime_br',[self.episode(1)]))[0]
        both=c.extend_main(old,[dict(v,name='SBT'),v])
        self.assertTrue(both.startswith(old))
        self.assertEqual(both.count('#EXTINF:'),2)
        self.assertEqual(c.extend_main(both,[v]),both)
        self.assertEqual(c.extend_main(both,[]),both)
        custom='#EXTINF:-1,Novo\nhttps://a.org/novo.m3u8\n'
        self.assertIn(custom,c.extend_main(both+custom,[v]))
        self.assertTrue(m.accept(both,old))
        self.assertFalse(m.accept(old,both))

    def test_variante(self):
        master=['#EXTM3U','#EXT-X-STREAM-INF:BANDWIDTH=500,RESOLUTION=854x480','480.m3u8',
                '#EXT-X-STREAM-INF:BANDWIDTH=900,RESOLUTION=1920x1080','low.m3u8',
                '#EXT-X-STREAM-INF:BANDWIDTH=2000,RESOLUTION=1920x1080','high.m3u8']
        with patch.object(m,'manifest',side_effect=lambda u:(u,master if 'master' in u else ['#EXTM3U'])):
            self.assertEqual(m.choose('https://x.org/master.m3u8')[0],'https://x.org/high.m3u8')

    def test_fim_de_filme(self):
        manifest=['#EXTM3U','#EXTINF:60,','sample.ts','#EXT-X-ENDLIST']
        with patch.object(m,'fetch',return_value=(b'a'*1600,'','')):
            with self.assertRaises(ValueError):m.part('https://x.org/',manifest,2000)
            self.assertTrue(m.part('https://x.org/',manifest,2000,allow_vod=True)[0])

    def test_limites_dos_catalogos(self):
        url='https://archive.org/download/exemplo/filme.mp4'
        rows=[('Boletim',url,'Movies | Memória (cinejornais e registros históricos)','#EXTINF:-1,Boletim'),
              ('Piloto S01E01',url,'Movies | Cinema aberto','#EXTINF:-1,Piloto S01E01')]
        selected=list(c.make('vod_mundo_filmes',rows))
        self.assertEqual(len(selected),1)
        self.assertTrue(selected[0]['series'])
        self.assertIn('tvg-episode="1"',c.render(selected))

    def test_titulo_com_virgula(self):
        url='https://archive.org/download/teste/teste.mp4'
        title='Exemplo, parte 2'
        row=next(c.make('vod_mundo_filmes',[(title,url,'Movies | Drama','#EXTINF:-1,Exemplo, parte 2')]))
        name,new_url,group,meta=next(m.catalog_details(c.render([row]),''))
        self.assertEqual((name,new_url,group),(title,url,'Acervo • Drama'))
        self.assertEqual(m.attr(meta,'tvg-name'),title)

    def test_hd_validade_e_falha(self):
        with TemporaryDirectory() as d:
            root=Path(d)
            index=list(c.make('vod_runtime_br',[self.episode(n) for n in (1,2,3,4)]))
            passed=[dict(x,height=h,audio='aac',frames=3) for x,h in zip(index,[720,1080,480,720])]
            c.save_hd(root,index,index,passed,c.date(2026,1,1))
            path=root/'series-hd.m3u'
            self.assertEqual(path.read_text().count('#EXTINF:'),3)
            self.assertNotIn('E03',path.read_text())
            c.save_hd(root,index,index[:1],[],c.date(2026,1,2))
            self.assertEqual(path.read_text().count('#EXTINF:'),2)
            self.assertNotIn('E01',path.read_text())
            c.save_hd(root,index,index[:1],passed[:1],c.date(2026,1,15))
            self.assertEqual(path.read_text().count('#EXTINF:'),1)
            self.assertIn('x-checked="2026-01-15"',path.read_text())

    def test_sublink_hls_longo(self):
        domain = 'pluto-br-ssiptv.bepigaucho.workers.dev'
        path = '/hls?u='+'A'*3500
        with patch.object(m.socket,'getaddrinfo',return_value=[(0,0,0,'',('8.8.8.8',443))]):
            self.assertTrue(m.safe('https://'+domain+path))
            for host in ('x.org','a.pluto.tv.fake.org','127.0.0.1'):
                with self.assertRaises(ValueError):m.safe('https://'+host+path)
            with self.assertRaises(ValueError):m.safe('http://'+domain+path)
            with self.assertRaises(ValueError):m.safe('https://'+domain+path*6)

    def test_so_midia_amostrada(self):
        episode=next(c.make('vod_runtime_br',[self.episode(4)]))
        self.assertFalse(c.checked([dict(episode,ok=True)]))
        tested=dict(episode,ok=True,height=1080,audio='aac',frames=5)
        self.assertIn('Full HD',c.checked([tested])[0]['group'])

if __name__=='__main__':unittest.main()
