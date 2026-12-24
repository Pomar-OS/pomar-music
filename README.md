🇧🇷 Português · [🇺🇸 English](README.en.md)

# Pomar Música

O tocador e a biblioteca: álbuns com capa, artistas, músicas, playlists e busca, com controle pela Central de Controle e pelas teclas de mídia.

Faz parte do **[Pomar OS](https://github.com/Pomar-OS/pomar-os)**, que dá o jeito do Mac a qualquer computador com Ubuntu 24.04, principalmente aos Macs antigos. O desenvolvimento acontece no `pomar-os`; este repositório é uma cópia sincronizada a cada versão, para quem quer estudar ou reaproveitar só este programa.

![Música](https://raw.githubusercontent.com/Pomar-OS/pomar-os/main/docs/imagens/musica.webp)

## O que faz

- Adicionados Recentemente, Artistas, Álbuns e Músicas; busca sem acento
- Playlists: criar, renomear, apagar e tirar faixas; Reproduzir em Seguida
- Arrastar arquivos copia para Música/Artista/Álbum, com a capa
- Capas embutidas (MP3, M4A, FLAC, Ogg) ou cover.jpg; biblioteca rápida, só relê o que mudou
- Aparece na Central de Controle e responde às teclas de mídia (MPRIS)

## Atalhos

| Atalho | O que faz |
|---|---|
| Espaço | tocar/pausar |
| ⌘→ / ⌘← | próxima / anterior |
| ⌘↑ / ⌘↓ | volume |
| ⌘N | nova playlist |
| ⌘F | buscar |

## Usar

O jeito mais simples é instalar o Pomar OS inteiro: veja o [guia de instalação](https://github.com/Pomar-OS/pomar-os/blob/main/docs/INSTALAR.md).

Para estudar ou rodar só este programa num Ubuntu 24.04 com KDE Plasma 5, o código está em `src/` (com `src/comum/`, a biblioteca comum dos apps). As dependências de cada app estão na etapa `75-macos.sh` do pomar-os.

Os nomes que aparecem na tela vêm do pacote de marca (`src/comum/marca.py`).

## Testes

Os arquivos `teste_*.py` rodam sem tela (`QT_QPA_PLATFORM=offscreen`), com dados e serviços falsos.

## Licença e autores

GPL-3.0. Criado por **Alan Grossi** e **Claude** (Anthropic), 2026.

