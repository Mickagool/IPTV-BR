# IPTV-BR

No aplicativo de IPTV, escolha **Adicionar lista por URL** e cole um link da tabela. Cada arquivo já traz os endereços de reprodução. Para ver os títulos novos, atualize a lista no app.

| Para assistir | URL para copiar |
| --- | --- |
| Filmes com amostra de 720p ou superior | https://raw.githubusercontent.com/Mickagool/IPTV-BR/main/filmes-hd.m3u |
| Episódios com amostra de 720p ou superior | https://raw.githubusercontent.com/Mickagool/IPTV-BR/main/series-hd.m3u |
| Seleção com áudio e imagem testados, em ordem de resolução | https://raw.githubusercontent.com/Mickagool/IPTV-BR/main/testados.m3u |
| Filmes por gênero, com destaques e cinema nacional | https://raw.githubusercontent.com/Mickagool/IPTV-BR/main/filmes.m3u |
| Séries, novelas e animações por episódio | https://raw.githubusercontent.com/Mickagool/IPTV-BR/main/series.m3u |
| TV aberta, canais e seleção geral | https://raw.githubusercontent.com/Mickagool/IPTV-BR/main/playlist.m3u |

## Como escolher

- **Filmes HD** e **Séries HD** guardam os resultados dos últimos 14 dias. Cada linha indica a data da amostra em `x-checked` e a resolução em `tvg-quality`. Se uma seleção inteira ficar sem resultados, a última versão datada é preservada. Para ver todos os episódios, abra o catálogo de séries.
- **Testados** reúne os canais e vídeos que passaram pela verificação de áudio e imagem na última publicação. Os itens em Full HD aparecem primeiro. O grupo mostra a resolução da amostra. A qualidade do HLS pode se ajustar à conexão.
- **Filmes** e **Séries** são catálogos mais amplos. Incluem títulos de acervo e novidades dos provedores. Nem todo vídeo foi testado. O idioma, a disponibilidade regional e a qualidade dependem da origem.
- **TV** mantém a numeração inicial dos canais. A parte automática fica no fim da lista.

## Atualização

O [GitHub Actions](https://github.com/Mickagool/IPTV-BR/actions/workflows/update.yml) está programado para rodar a cada seis horas. A cada rodada, ele consulta as [fontes](sources.txt) e testa uma amostra rotativa do catálogo. Se um catálogo de vídeo falhar ou perder mais de um quarto dos itens de uma vez, o gerador mantém a versão anterior daquela fonte.

O [catálogo atualizado da Runtime](https://github.com/josemtocco/runtime-vod-m3u/tree/main/playlists) e a [coleção de filmes e episódios da Runtime](https://github.com/josemtocco/runtime-vod-m3u/tree/main/Playlists) são arquivos distintos. A [seleção da Pluto Brasil](https://github.com/josemtocco/plutovod) usa um serviço comunitário para abrir os vídeos. Outros acervos vêm do [IPTV Mundial](https://github.com/0uand/iptv-mundial) e da [coleção de clássicos](https://github.com/julioCarv/lista-iptv-brasil-gratuita).

O repositório guarda os índices. As mídias são reproduzidas pelos respectivos serviços.
