#!/usr/bin/env python3
"""Música: player e biblioteca no estilo do Apple Music (antigo iTunes) do macOS.

- Barra superior: aleatório, anterior, reproduzir, próxima, repetir; visor no centro (capa, título,
  artista — álbum, progresso clicável); volume e Próximas (fila) à direita.
- Barra lateral: busca; Biblioteca (Adicionados Recentemente, Artistas, Álbuns, Músicas); Playlists.
- Álbuns em grade com capa; página do álbum com Reproduzir e Aleatório; tabela de músicas ordenável.
- Menu de contexto: Reproduzir, Reproduzir em Seguida, Adicionar à Playlist, Mostrar no Finder, Apagar.
- Arrastar arquivos ou pastas para a janela copia para ~/Música/Artista/Álbum (como o iTunes).
- Abrir um arquivo de fora (macbook-musica arquivo.mp3) toca sem importar.
- MPRIS: aparece na Central de Controle e responde às teclas de mídia.
Tags e capas pelo mutagen; som pelo QtMultimedia (GStreamer). Biblioteca em cache: abre na hora.
"""
import hashlib
import json
import os
import random
import shutil
import subprocess
import sys
import time
import unicodedata

try:
    import marca                      # comum/marca.py: nomes da marca ativa (Pomar, ou o pacote instalado)
except ImportError:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'comum'))
    import marca
from PyQt5.QtCore import (QAbstractTableModel, QEvent, QModelIndex, QObject, QPoint, QPointF, QRect, QRectF, QSize,
                          QSortFilterProxyModel, QStandardPaths, QTimer, QUrl, Qt, pyqtSignal)
from PyQt5.QtGui import (QColor, QFont, QFontMetrics, QIcon, QImage, QKeySequence, QLinearGradient, QPainter,
                         QPainterPath, QPalette, QPen, QPixmap, QPolygonF)
from PyQt5.QtWidgets import (QAbstractItemView, QAction, QApplication, QFileDialog, QFrame, QHBoxLayout,
                             QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
                             QMenu, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSplitter, QStackedWidget,
                             QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableView, QVBoxLayout, QWidget)

__version__ = '1.0.0'
VERMELHO = QColor(250, 45, 72)          # o vermelho do Apple Music
EXTENSOES = ('.mp3', '.m4a', '.mp4', '.aac', '.flac', '.ogg', '.oga', '.opus', '.wav', '.wma', '.aiff', '.aif')
VERSAO_CACHE = 1


def _dir(env, loc, sub):
    if os.environ.get(env):
        p = os.environ[env]
    else:
        p = os.path.join(QStandardPaths.writableLocation(loc), sub) if sub else QStandardPaths.writableLocation(loc)
    os.makedirs(p, exist_ok=True)
    return p


def pasta_musica():
    return _dir('MACBOOK_MUSICA_PASTA', QStandardPaths.MusicLocation, '')


def pasta_config():
    base = os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config')
    p = os.path.join(base, 'macbook-musica')
    os.makedirs(p, exist_ok=True)
    return p


def pasta_cache():
    base = os.environ.get('XDG_CACHE_HOME') or os.path.expanduser('~/.cache')
    p = os.path.join(base, 'macbook-musica')
    os.makedirs(os.path.join(p, 'capas'), exist_ok=True)
    return p


def sem_acento(t):
    return ''.join(c for c in unicodedata.normalize('NFD', t or '') if unicodedata.category(c) != 'Mn').lower()


def tempo(seg):
    seg = int(max(0, seg or 0))
    return f'{seg // 3600}:{seg // 60 % 60:02d}:{seg % 60:02d}' if seg >= 3600 else f'{seg // 60}:{seg % 60:02d}'


def tema_escuro():
    try:
        with open(os.path.expanduser('~/.config/macbook-aparencia')) as f:
            return f.read().strip() == 'escuro'
    except OSError:
        return QApplication.palette().color(QPalette.Window).lightness() < 128


# ---------------------------------------------------------------- tags e capas
def _primeiro(v):
    if isinstance(v, (list, tuple)):
        return str(v[0]) if v else ''
    return str(v) if v is not None else ''


def _numero(v):
    try:
        return int(str(_primeiro(v)).split('/')[0])
    except ValueError:
        return 0


def _imagem_embutida(caminho):
    try:
        import mutagen
        f = mutagen.File(caminho)
    except Exception:
        return None
    if f is None:
        return None
    try:
        if hasattr(f, 'pictures') and f.pictures:                       # FLAC
            return f.pictures[0].data
        tags = f.tags
        if tags is None:
            return None
        if hasattr(tags, 'getall'):                                     # ID3
            fotos = tags.getall('APIC')
            if fotos:
                return fotos[0].data
        if 'covr' in tags:                                              # MP4
            return bytes(tags['covr'][0])
        if 'metadata_block_picture' in tags:                            # Ogg/Opus
            import base64
            from mutagen.flac import Picture
            return Picture(base64.b64decode(tags['metadata_block_picture'][0])).data
    except Exception:
        return None
    return None


def _capa_da_pasta(pasta):
    try:
        nomes = os.listdir(pasta)
    except OSError:
        return None
    pref = ('cover', 'folder', 'front', 'capa', 'album')
    imgs = [n for n in nomes if n.lower().endswith(('.jpg', '.jpeg', '.png'))]
    for p in pref:
        for n in imgs:
            if n.lower().startswith(p):
                return os.path.join(pasta, n)
    return os.path.join(pasta, imgs[0]) if len(imgs) == 1 else None


def guardar_capa(chave, dados=None, arquivo=None):
    """Capa reduzida (600 px) no cache; devolve o caminho."""
    destino = os.path.join(pasta_cache(), 'capas', hashlib.sha1(chave.encode()).hexdigest()[:20] + '.jpg')
    if os.path.exists(destino):
        return destino
    img = QImage()
    if dados:
        img.loadFromData(dados)
    elif arquivo:
        img.load(arquivo)
    if img.isNull():
        return ''
    if img.width() > 600 or img.height() > 600:
        img = img.scaled(600, 600, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    img.save(destino, 'JPG', 88)
    return destino


def ler_faixa(caminho):
    d = {'caminho': caminho, 'titulo': '', 'artista': '', 'album': '', 'artista_album': '', 'faixa': 0,
         'disco': 0, 'ano': '', 'genero': '', 'duracao': 0.0, 'capa': ''}
    try:
        import mutagen
        f = mutagen.File(caminho, easy=True)
    except Exception:
        f = None
    if f is not None:
        t = f.tags or {}
        g = lambda k: _primeiro(t.get(k)) if hasattr(t, 'get') else ''
        d.update(titulo=g('title'), artista=g('artist'), album=g('album'),
                 artista_album=g('albumartist'), faixa=_numero(t.get('tracknumber') if hasattr(t, 'get') else 0),
                 disco=_numero(t.get('discnumber') if hasattr(t, 'get') else 0), ano=g('date')[:4], genero=g('genre'))
        try:
            d['duracao'] = float(f.info.length)
        except Exception:
            pass
    if not d['titulo']:
        d['titulo'] = os.path.splitext(os.path.basename(caminho))[0]
    d['artista'] = d['artista'] or 'Artista Desconhecido'
    d['album'] = d['album'] or 'Álbum Desconhecido'
    d['artista_album'] = d['artista_album'] or d['artista']
    chave = f'{d["artista_album"]}\x00{d["album"]}'
    dados = _imagem_embutida(caminho)
    if dados:
        d['capa'] = guardar_capa(chave + '\x00emb', dados=dados)
    else:
        c = _capa_da_pasta(os.path.dirname(caminho))
        if c:
            d['capa'] = guardar_capa(chave + '\x00' + c, arquivo=c)
    return d


class Biblioteca:
    """Faixas de ~/Música (e das pastas extras), com cache por caminho, tamanho e data."""

    def __init__(self):
        self.faixas = []
        self.arq_cache = os.path.join(pasta_cache(), 'biblioteca.json')

    def varrer(self, pastas=None):
        pastas = pastas or [pasta_musica()]
        try:
            with open(self.arq_cache) as f:
                c = json.load(f)
            antigo = {x['caminho']: x for x in c.get('faixas', [])} if c.get('versao') == VERSAO_CACHE else {}
        except (OSError, ValueError):
            antigo = {}
        novas = []
        for raiz in pastas:
            for d, _, arqs in os.walk(raiz):
                for n in arqs:
                    if not n.lower().endswith(EXTENSOES) or n.startswith('.'):
                        continue
                    p = os.path.join(d, n)
                    try:
                        st = os.stat(p)
                    except OSError:
                        continue
                    a = antigo.get(p)
                    if a and a.get('mtime') == st.st_mtime and a.get('tamanho') == st.st_size \
                            and (not a.get('capa') or os.path.exists(a['capa'])):
                        novas.append(a)
                        continue
                    x = ler_faixa(p)
                    x['mtime'], x['tamanho'] = st.st_mtime, st.st_size
                    x['adicionada'] = (a or {}).get('adicionada') or time.time()
                    novas.append(x)
        self.faixas = novas
        self.gravar_cache()
        return novas

    def gravar_cache(self):
        tmp = self.arq_cache + '.tmp'
        with open(tmp, 'w') as f:
            json.dump({'versao': VERSAO_CACHE, 'faixas': self.faixas}, f)
        os.replace(tmp, self.arq_cache)

    def albuns(self):
        g = {}
        for x in self.faixas:
            k = (x['artista_album'], x['album'])
            a = g.setdefault(k, {'artista': k[0], 'album': k[1], 'faixas': [], 'capa': '', 'ano': '', 'genero': '',
                                 'adicionado': 0})
            a['faixas'].append(x)
            a['capa'] = a['capa'] or x.get('capa', '')
            a['ano'] = a['ano'] or x.get('ano', '')
            a['genero'] = a['genero'] or x.get('genero', '')
            a['adicionado'] = max(a['adicionado'], x.get('adicionada', 0))
        for a in g.values():
            a['faixas'].sort(key=lambda x: (x.get('disco', 0), x.get('faixa', 0), sem_acento(x['titulo'])))
        return sorted(g.values(), key=lambda a: (sem_acento(a['album']), sem_acento(a['artista'])))

    def artistas(self):
        return sorted({x['artista_album'] for x in self.faixas}, key=sem_acento)

    def buscar(self, termo):
        t = sem_acento(termo).split()
        if not t:
            return []
        return [x for x in self.faixas
                if all(p in sem_acento(f'{x["titulo"]} {x["artista"]} {x["album"]} {x.get("genero", "")}') for p in t)]


def destino_importacao(x):
    def limpo(s):
        return ''.join('_' if c in '/\\:*?"<>|' else c for c in s).strip(' .') or 'Desconhecido'
    nome = os.path.basename(x['caminho'])
    if x.get('faixa'):
        nome = f'{x["faixa"]:02d} {limpo(x["titulo"])}{os.path.splitext(nome)[1].lower()}'
    return os.path.join(pasta_musica(), limpo(x['artista_album']), limpo(x['album']), nome)


# ---------------------------------------------------------------- som
class Tocador(QObject):
    """QMediaPlayer por trás de uma interface pequena (os testes trocam por um falso)."""
    posicao = pyqtSignal(int)        # ms
    duracao = pyqtSignal(int)
    tocando = pyqtSignal(bool)
    terminou = pyqtSignal()
    erro = pyqtSignal(str)

    def __init__(self, pai=None):
        super().__init__(pai)
        from PyQt5.QtMultimedia import QMediaContent, QMediaPlayer
        self._mc = QMediaContent
        self.p = QMediaPlayer(self)
        self.p.setNotifyInterval(250)
        self.p.positionChanged.connect(lambda v: self.posicao.emit(int(v)))
        self.p.durationChanged.connect(lambda v: self.duracao.emit(int(v)))
        self.p.stateChanged.connect(lambda s: self.tocando.emit(s == QMediaPlayer.PlayingState))
        self.p.mediaStatusChanged.connect(lambda s: self.terminou.emit() if s == QMediaPlayer.EndOfMedia else None)
        self.p.error.connect(lambda *_: self.erro.emit(self.p.errorString()))

    def abrir(self, caminho):
        self.p.setMedia(self._mc(QUrl.fromLocalFile(caminho)))

    def tocar(self):
        self.p.play()

    def pausar(self):
        self.p.pause()

    def parar(self):
        self.p.stop()

    def buscar(self, ms):
        self.p.setPosition(int(ms))

    def pos(self):
        return int(self.p.position())

    def set_volume(self, v):
        self.p.setVolume(int(v))


# ---------------------------------------------------------------- fila e controle
class Controle(QObject):
    """Fila, aleatório, repetir e estado de reprodução, sem nada de tela."""
    mudou_faixa = pyqtSignal(object)
    mudou_estado = pyqtSignal(bool)
    mudou_fila = pyqtSignal()
    progresso = pyqtSignal(int, int)

    def __init__(self, tocador):
        super().__init__()
        self.t = tocador
        self.fila = []
        self.ordem = []          # índices da fila na ordem de reprodução (embaralhada no aleatório)
        self.i = -1
        self.aleatorio = False
        self.repetir = 'nao'     # nao | todas | uma
        self.atual = None
        self.esta_tocando = False
        self.ms, self.total = 0, 0
        self.volume = 70
        tocador.posicao.connect(self._pos)
        tocador.duracao.connect(self._dur)
        tocador.tocando.connect(self._estado)
        tocador.terminou.connect(self._fim)
        tocador.set_volume(self.volume)

    def _pos(self, ms):
        self.ms = ms
        self.progresso.emit(ms, self.total)

    def _dur(self, ms):
        self.total = ms
        self.progresso.emit(self.ms, ms)

    def _estado(self, v):
        self.esta_tocando = v
        self.mudou_estado.emit(v)

    def tocar_lista(self, faixas, inicio=0, embaralhar=None):
        if not faixas:
            return
        self.fila = list(faixas)
        if embaralhar is not None:
            self.aleatorio = embaralhar
        n = list(range(len(self.fila)))
        inicio = max(0, min(inicio, len(n) - 1))
        if self.aleatorio:
            n.remove(inicio)
            random.shuffle(n)
            self.ordem, self.i = [inicio] + n, 0
        else:
            self.ordem, self.i = n, inicio
        self._carregar()

    def _carregar(self, tocar=True):
        if not (0 <= self.i < len(self.ordem)):
            return
        self.atual = self.fila[self.ordem[self.i]]
        self.ms, self.total = 0, int(self.atual.get('duracao', 0) * 1000)
        self.t.abrir(self.atual['caminho'])
        if tocar:
            self.t.tocar()
        self.mudou_faixa.emit(self.atual)
        self.mudou_fila.emit()

    def alternar(self):
        if self.atual is None:
            return False
        if self.esta_tocando:
            self.t.pausar()
        else:
            self.t.tocar()
        return True

    def proxima(self, auto=False):
        if self.atual is None:
            return
        if auto and self.repetir == 'uma':
            self.t.buscar(0)
            self.t.tocar()
            return
        if self.i + 1 < len(self.ordem):
            self.i += 1
        elif self.repetir == 'todas' and self.ordem:
            if self.aleatorio:
                random.shuffle(self.ordem)
            self.i = 0
        else:
            self.t.parar()
            self.i = len(self.ordem) - 1
            self.t.buscar(0)
            self._estado(False)
            return
        self._carregar()

    def anterior(self):
        if self.atual is None:
            return
        if self.t.pos() > 3000 or self.i == 0:          # como no iTunes: volta ao começo da música
            self.t.buscar(0)
            return
        self.i -= 1
        self._carregar()

    def _fim(self):
        self.proxima(auto=True)

    def buscar(self, ms):
        self.t.buscar(ms)

    def set_aleatorio(self, v):
        self.aleatorio = v
        if self.atual is not None and self.fila:
            atual_idx = self.indice_atual()
            n = list(range(len(self.fila)))
            if v:
                n.remove(atual_idx)
                random.shuffle(n)
                self.ordem, self.i = [atual_idx] + n, 0
            else:
                self.ordem, self.i = n, atual_idx
        self.mudou_fila.emit()

    def indice_atual(self):
        return self.ordem[self.i] if self.atual is not None and 0 <= self.i < len(self.ordem) else -1

    def proximas(self):
        """As faixas que ainda vão tocar, na ordem."""
        return [self.fila[k] for k in self.ordem[self.i + 1:]] if self.atual is not None else []

    def em_seguida(self, faixas):
        if self.atual is None:
            self.tocar_lista(faixas)
            return
        pos = self.indice_atual() + 1
        for j, x in enumerate(faixas):
            self.fila.insert(pos + j, x)
        self.ordem = [k + len(faixas) if k >= pos else k for k in self.ordem]
        self.ordem[self.i + 1:self.i + 1] = list(range(pos, pos + len(faixas)))
        self.mudou_fila.emit()

    def set_volume(self, v):
        self.volume = max(0, min(100, int(v)))
        self.t.set_volume(self.volume)


# ---------------------------------------------------------------- MPRIS (Central de Controle, teclas de mídia)
_LACO_DBUS = False


def criar_mpris(janela):
    try:
        import dbus
        import dbus.service
        from dbus.mainloop.pyqt5 import DBusQtMainLoop
    except Exception:
        return None
    global _LACO_DBUS
    if not _LACO_DBUS:                       # antes de qualquer conexão com o barramento
        DBusQtMainLoop(set_as_default=True)
        _LACO_DBUS = True
    RAIZ, PLAYER = 'org.mpris.MediaPlayer2', 'org.mpris.MediaPlayer2.Player'

    class Mpris(dbus.service.Object):
        def __init__(self):
            self.nome = dbus.service.BusName('org.mpris.MediaPlayer2.macbook_musica', dbus.SessionBus())
            super().__init__(self.nome, '/org/mpris/MediaPlayer2')

        def _meta(self):
            x = janela.ctl.atual
            if not x:
                return dbus.Dictionary({'mpris:trackid': dbus.ObjectPath('/org/mpris/MediaPlayer2/TrackList/NoTrack')},
                                       signature='sv')
            m = {'mpris:trackid': dbus.ObjectPath('/br/projeto/musica/' + hashlib.sha1(x['caminho'].encode()).hexdigest()),
                 'mpris:length': dbus.Int64(int(x.get('duracao', 0) * 1e6)),
                 'xesam:title': x['titulo'], 'xesam:artist': dbus.Array([x['artista']], signature='s'),
                 'xesam:album': x['album'], 'xesam:url': QUrl.fromLocalFile(x['caminho']).toString()}
            if x.get('capa'):
                m['mpris:artUrl'] = QUrl.fromLocalFile(x['capa']).toString()
            return dbus.Dictionary(m, signature='sv')

        def props(self, iface):
            c = janela.ctl
            if iface == RAIZ:
                return {'CanQuit': True, 'CanRaise': True, 'HasTrackList': False, 'Identity': 'Música',
                        'DesktopEntry': 'macbook-musica', 'SupportedUriSchemes': dbus.Array(['file'], signature='s'),
                        'SupportedMimeTypes': dbus.Array(['audio/mpeg', 'audio/flac', 'audio/mp4'], signature='s')}
            return {'PlaybackStatus': 'Playing' if c.esta_tocando else ('Paused' if c.atual else 'Stopped'),
                    'LoopStatus': {'nao': 'None', 'todas': 'Playlist', 'uma': 'Track'}[c.repetir],
                    'Shuffle': c.aleatorio, 'Metadata': self._meta(), 'Volume': c.volume / 100.0,
                    'Position': dbus.Int64(c.ms * 1000), 'Rate': 1.0, 'MinimumRate': 1.0, 'MaximumRate': 1.0,
                    'CanGoNext': c.atual is not None, 'CanGoPrevious': c.atual is not None,
                    'CanPlay': True, 'CanPause': True, 'CanSeek': True, 'CanControl': True}

        @dbus.service.method('org.freedesktop.DBus.Properties', in_signature='ss', out_signature='v')
        def Get(self, iface, prop):
            return self.props(iface)[prop]

        @dbus.service.method('org.freedesktop.DBus.Properties', in_signature='s', out_signature='a{sv}')
        def GetAll(self, iface):
            return self.props(iface)

        @dbus.service.method('org.freedesktop.DBus.Properties', in_signature='ssv')
        def Set(self, iface, prop, valor):
            if prop == 'Volume':
                janela.mudar_volume(int(float(valor) * 100))
            elif prop == 'Shuffle':
                janela.ctl.set_aleatorio(bool(valor))
            elif prop == 'LoopStatus':
                janela.ctl.repetir = {'None': 'nao', 'Playlist': 'todas', 'Track': 'uma'}.get(str(valor), 'nao')
            janela.atualizar_botoes()

        @dbus.service.signal('org.freedesktop.DBus.Properties', signature='sa{sv}as')
        def PropertiesChanged(self, iface, mudou, invalidas):
            pass

        def avisar(self):
            self.PropertiesChanged(PLAYER, {k: v for k, v in self.props(PLAYER).items()
                                            if k in ('PlaybackStatus', 'Metadata', 'Shuffle', 'LoopStatus', 'Volume')},
                                   [])

        @dbus.service.method(RAIZ)
        def Raise(self):
            janela.showNormal()
            janela.raise_()
            janela.activateWindow()

        @dbus.service.method(RAIZ)
        def Quit(self):
            janela.close()

        @dbus.service.method(PLAYER)
        def PlayPause(self):
            janela.reproduzir()

        @dbus.service.method(PLAYER)
        def Play(self):
            if not janela.ctl.esta_tocando:
                janela.reproduzir()

        @dbus.service.method(PLAYER)
        def Pause(self):
            if janela.ctl.esta_tocando:
                janela.ctl.alternar()

        @dbus.service.method(PLAYER)
        def Stop(self):
            janela.ctl.t.parar()

        @dbus.service.method(PLAYER)
        def Next(self):
            janela.ctl.proxima()

        @dbus.service.method(PLAYER)
        def Previous(self):
            janela.ctl.anterior()

        @dbus.service.method(PLAYER, in_signature='x')
        def Seek(self, us):
            janela.ctl.buscar(max(0, janela.ctl.ms + us // 1000))

        @dbus.service.method(PLAYER, in_signature='ox')
        def SetPosition(self, _faixa, us):
            janela.ctl.buscar(us // 1000)

        @dbus.service.method(PLAYER, in_signature='s')
        def OpenUri(self, uri):
            janela.abrir_arquivos([QUrl(uri).toLocalFile()])

    try:
        return Mpris()
    except Exception:
        return None


# ---------------------------------------------------------------- desenho
def cores():
    if tema_escuro():
        return {'fundo': QColor(30, 30, 32), 'lateral': QColor(40, 40, 43), 'barra': QColor(44, 44, 47),
                'texto': QColor(240, 240, 242), 'sub': QColor(160, 160, 166), 'linha': QColor(255, 255, 255, 22),
                'visor': QColor(58, 58, 62), 'sel': QColor(255, 255, 255, 30), 'zebra': QColor(255, 255, 255, 8)}
    return {'fundo': QColor(255, 255, 255), 'lateral': QColor(242, 242, 245), 'barra': QColor(246, 246, 248),
            'texto': QColor(28, 28, 30), 'sub': QColor(128, 128, 134), 'linha': QColor(0, 0, 0, 22),
            'visor': QColor(232, 232, 236), 'sel': QColor(0, 0, 0, 22), 'zebra': QColor(0, 0, 0, 7)}


def css(c):
    return f'rgba({c.red()},{c.green()},{c.blue()},{c.alpha()})'


def simbolo(nome, cor, tam):
    px = QPixmap(tam, tam)
    px.fill(Qt.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(tam / 24, tam / 24)
    lapis = QPen(cor, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(lapis)
    p.setBrush(Qt.NoBrush)

    def cheio():
        p.setPen(Qt.NoPen)
        p.setBrush(cor)
    if nome == 'play':
        cheio()
        p.drawPolygon(QPolygonF([QPointF(6, 3.5), QPointF(20.5, 12), QPointF(6, 20.5)]))
    elif nome == 'pausa':
        cheio()
        p.drawRoundedRect(QRectF(5.5, 4, 4.5, 16), 1.2, 1.2)
        p.drawRoundedRect(QRectF(14, 4, 4.5, 16), 1.2, 1.2)
    elif nome in ('prox', 'ant'):
        cheio()
        if nome == 'ant':
            p.translate(24, 0)
            p.scale(-1, 1)
        p.drawPolygon(QPolygonF([QPointF(1.5, 6), QPointF(11.5, 12), QPointF(1.5, 18)]))
        p.drawPolygon(QPolygonF([QPointF(11.5, 6), QPointF(21.5, 12), QPointF(11.5, 18)]))
    elif nome == 'aleatorio':
        p.drawLine(QPointF(3, 7), QPointF(7, 7))
        cam = QPainterPath()
        cam.moveTo(7, 7)
        cam.cubicTo(12, 7, 12, 17, 17, 17)
        cam.lineTo(20, 17)
        p.drawPath(cam)
        p.drawLine(QPointF(3, 17), QPointF(7, 17))
        cam = QPainterPath()
        cam.moveTo(7, 17)
        cam.cubicTo(12, 17, 12, 7, 17, 7)
        cam.lineTo(20, 7)
        p.drawPath(cam)
        for y in (7, 17):
            p.drawLine(QPointF(17.5, y - 2.8), QPointF(20.5, y))
            p.drawLine(QPointF(17.5, y + 2.8), QPointF(20.5, y))
    elif nome in ('repetir', 'repetir1'):
        p.drawRoundedRect(QRectF(3.5, 7, 17, 10), 4, 4)
        cheio()
        p.drawPolygon(QPolygonF([QPointF(14, 4), QPointF(18, 7), QPointF(14, 10)]))
        if nome == 'repetir1':
            f = QFont()
            f.setPixelSize(8)
            f.setBold(True)
            p.setFont(f)
            p.setPen(cor)
            p.drawText(QRectF(8, 8, 8, 8), Qt.AlignCenter, '1')
    elif nome == 'som':
        cheio()
        cam = QPainterPath()
        cam.moveTo(3, 9)
        cam.lineTo(7, 9)
        cam.lineTo(12, 4.5)
        cam.lineTo(12, 19.5)
        cam.lineTo(7, 15)
        cam.lineTo(3, 15)
        cam.closeSubpath()
        p.drawPath(cam)
        p.setPen(lapis)
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(10, 8, 8, 8), -60 * 16, 120 * 16)
        p.drawArc(QRectF(9, 4.5, 13, 15), -60 * 16, 120 * 16)
    elif nome == 'fila':
        for y in (6, 12, 18):
            p.drawLine(QPointF(8, y), QPointF(21, y))
        cheio()
        for y in (6, 12, 18):
            p.drawEllipse(QPointF(4, y), 1.4, 1.4)
    elif nome == 'nota':
        cheio()
        p.drawEllipse(QRectF(4, 15, 6.5, 5.5))
        p.drawEllipse(QRectF(13, 13, 6.5, 5.5))
        p.setPen(lapis)
        p.drawLine(QPointF(10, 17.5), QPointF(10, 5))
        p.drawLine(QPointF(19, 15.5), QPointF(19, 3))
        p.drawLine(QPointF(10, 5), QPointF(19, 3))
    elif nome == 'relogio':
        p.drawEllipse(QRectF(3.5, 3.5, 17, 17))
        p.drawLine(QPointF(12, 7), QPointF(12, 12))
        p.drawLine(QPointF(12, 12), QPointF(15.5, 14))
    elif nome == 'microfone':
        p.drawRoundedRect(QRectF(8.5, 3, 7, 11), 3.5, 3.5)
        p.drawArc(QRectF(5.5, 7, 13, 10), 180 * 16, 180 * 16)
        p.drawLine(QPointF(12, 17), QPointF(12, 21))
    elif nome == 'album':
        p.drawRoundedRect(QRectF(3.5, 3.5, 17, 17), 2.5, 2.5)
        p.drawEllipse(QRectF(8.5, 8.5, 7, 7))
    elif nome == 'musicas':
        p.drawLine(QPointF(3, 6), QPointF(14, 6))
        p.drawLine(QPointF(3, 11), QPointF(14, 11))
        p.drawLine(QPointF(3, 16), QPointF(10, 16))
        cheio()
        p.drawEllipse(QRectF(13, 16, 5, 4.5))
        p.setPen(lapis)
        p.drawLine(QPointF(18, 18), QPointF(18, 8))
        p.drawLine(QPointF(18, 8), QPointF(21, 9))
    elif nome == 'playlist':
        p.drawLine(QPointF(3, 6), QPointF(13, 6))
        p.drawLine(QPointF(3, 11), QPointF(13, 11))
        p.drawLine(QPointF(3, 16), QPointF(9, 16))
        cheio()
        p.drawEllipse(QRectF(12.5, 15.5, 5, 4.5))
        p.setPen(lapis)
        p.drawLine(QPointF(17.5, 17.5), QPointF(17.5, 5))
        p.drawLine(QPointF(17.5, 5), QPointF(21, 6.5))
    elif nome == 'mais':
        p.drawLine(QPointF(12, 5), QPointF(12, 19))
        p.drawLine(QPointF(5, 12), QPointF(19, 12))
    elif nome == 'alto':
        cheio()
        cam = QPainterPath()
        cam.moveTo(3, 9)
        cam.lineTo(7, 9)
        cam.lineTo(12, 4.5)
        cam.lineTo(12, 19.5)
        cam.lineTo(7, 15)
        cam.lineTo(3, 15)
        cam.closeSubpath()
        p.drawPath(cam)
        p.setPen(lapis)
        p.drawArc(QRectF(10, 8, 8, 8), -60 * 16, 120 * 16)
    p.end()
    return px


def capa_padrao(tam, escuro):
    """Capa cinza com a nota, para álbuns sem capa."""
    img = QPixmap(tam, tam)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    g = QLinearGradient(0, 0, 0, tam)
    if escuro:
        g.setColorAt(0, QColor(78, 78, 84))
        g.setColorAt(1, QColor(56, 56, 60))
    else:
        g.setColorAt(0, QColor(222, 222, 228))
        g.setColorAt(1, QColor(196, 196, 204))
    cam = QPainterPath()
    cam.addRoundedRect(QRectF(0, 0, tam, tam), tam * 0.05, tam * 0.05)
    p.fillPath(cam, g)
    n = int(tam * 0.42)
    p.drawPixmap(int((tam - n) / 2), int((tam - n) / 2), simbolo('nota', QColor(255, 255, 255, 200) if escuro
                                                                 else QColor(140, 140, 150), n))
    p.end()
    return img


_CAPAS = {}


def capa(caminho, tam):
    escuro = tema_escuro()
    k = (caminho, tam, escuro)
    if k in _CAPAS:
        return _CAPAS[k]
    img = QImage(caminho) if caminho else QImage()
    if img.isNull():
        px = capa_padrao(tam, escuro)
    else:
        img = img.scaled(tam, tam, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        img = img.copy((img.width() - tam) // 2, (img.height() - tam) // 2, tam, tam)
        px = QPixmap(tam, tam)
        px.fill(Qt.transparent)
        p = QPainter(px)
        p.setRenderHint(QPainter.Antialiasing)
        cam = QPainterPath()
        cam.addRoundedRect(QRectF(0, 0, tam, tam), tam * 0.05, tam * 0.05)
        p.setClipPath(cam)
        p.drawImage(0, 0, img)
        p.end()
    if len(_CAPAS) > 600:
        _CAPAS.clear()
    _CAPAS[k] = px
    return px


class Botao(QWidget):
    clicado = pyqtSignal()

    def __init__(self, nome, tam=20, dica=''):
        super().__init__()
        self.nome, self.tam = nome, tam
        self.ativo = False           # aleatório/repetir ligados ficam vermelhos
        self.setFixedSize(tam + 14, tam + 14)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(dica)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = cores()
        cor = VERMELHO if self.ativo else c['texto']
        if not self.isEnabled():
            p.setOpacity(0.35)
        if self.ativo:
            cam = QPainterPath()
            cam.addRoundedRect(QRectF(self.rect()).adjusted(3, 3, -3, -3), 6, 6)
            p.fillPath(cam, QColor(VERMELHO.red(), VERMELHO.green(), VERMELHO.blue(), 36))
        p.drawPixmap(7, 7, simbolo(self.nome, cor, self.tam))

    def mouseReleaseEvent(self, e):
        if self.rect().contains(e.pos()) and self.isEnabled():
            self.clicado.emit()


class Visor(QWidget):
    """O "LCD" do iTunes: capa, título, artista — álbum e progresso clicável."""
    buscar = pyqtSignal(int)
    clicado = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.faixa = None
        self.ms, self.total = 0, 0
        self.setMinimumWidth(320)
        self.setMaximumWidth(560)
        self.setFixedHeight(46)

    def definir(self, faixa):
        self.faixa = faixa
        self.update()

    def prog(self, ms, total):
        self.ms, self.total = ms, total
        self.update()

    def ret_barra(self):
        return QRectF(50, self.height() - 8, self.width() - 62, 3)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = cores()
        cam = QPainterPath()
        cam.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 7, 7)
        p.fillPath(cam, c['visor'])
        if not self.faixa:
            p.drawPixmap(QRect((self.width() - 26) // 2, 10, 26, 26), simbolo('nota', c['sub'], 26))
            return
        p.drawPixmap(3, 3, capa(self.faixa.get('capa', ''), 40))
        f = QFont(self.font())
        f.setPixelSize(12)
        f.setBold(True)
        p.setFont(f)
        p.setPen(c['texto'])
        larg = self.width() - 62
        p.drawText(QRectF(50, 4, larg, 16), Qt.AlignHCenter | Qt.AlignVCenter,
                   QFontMetrics(f).elidedText(self.faixa['titulo'], Qt.ElideRight, int(larg)))
        f.setBold(False)
        f.setPixelSize(11)
        p.setFont(f)
        p.setPen(c['sub'])
        sub = f'{self.faixa["artista"]} — {self.faixa["album"]}'
        p.drawText(QRectF(50, 19, larg, 15), Qt.AlignHCenter | Qt.AlignVCenter,
                   QFontMetrics(f).elidedText(sub, Qt.ElideRight, int(larg)))
        b = self.ret_barra()
        p.fillRect(b, c['linha'])
        if self.total > 0:
            p.fillRect(QRectF(b.left(), b.top(), b.width() * min(1, self.ms / self.total), b.height()), c['sub'])
        f.setPixelSize(9)
        p.setFont(f)
        p.drawText(QRectF(50, b.top() - 12, 60, 11), Qt.AlignLeft, tempo(self.ms / 1000))
        p.drawText(QRectF(b.right() - 60, b.top() - 12, 60, 11), Qt.AlignRight,
                   '-' + tempo(max(0, self.total - self.ms) / 1000))

    def mousePressEvent(self, e):
        b = self.ret_barra().adjusted(0, -8, 0, 6)
        if self.faixa and self.total > 0 and b.contains(QPointF(e.pos())):
            v = (e.pos().x() - b.left()) / b.width()
            self.buscar.emit(int(max(0, min(1, v)) * self.total))
        elif self.faixa:
            self.clicado.emit()


class Volume(QWidget):
    mudou = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.valor = 70
        self.setFixedSize(96, 24)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = cores()
        y = self.height() / 2
        r = QRectF(4, y - 2, self.width() - 8, 4)
        cam = QPainterPath()
        cam.addRoundedRect(r, 2, 2)
        p.fillPath(cam, c['linha'])
        w = r.width() * self.valor / 100
        cam = QPainterPath()
        cam.addRoundedRect(QRectF(r.left(), r.top(), w, r.height()), 2, 2)
        p.fillPath(cam, c['sub'])
        p.setPen(QPen(QColor(0, 0, 0, 40), 1))
        p.setBrush(QColor(255, 255, 255))
        p.drawEllipse(QPointF(r.left() + w, y), 6, 6)

    def _de(self, x):
        self.valor = int(max(0, min(100, (x - 4) / (self.width() - 8) * 100)))
        self.update()
        self.mudou.emit(self.valor)

    def mousePressEvent(self, e):
        self._de(e.pos().x())

    def mouseMoveEvent(self, e):
        if e.buttons():
            self._de(e.pos().x())

    def wheelEvent(self, e):
        self.valor = max(0, min(100, self.valor + (5 if e.angleDelta().y() > 0 else -5)))
        self.update()
        self.mudou.emit(self.valor)


# ---------------------------------------------------------------- tabelas e grades
COLUNAS = [('titulo', 'Título'), ('artista', 'Artista'), ('album', 'Álbum'), ('genero', 'Gênero'),
           ('duracao', 'Duração')]


class ModeloMusicas(QAbstractTableModel):
    def __init__(self, janela):
        super().__init__()
        self.j = janela
        self.faixas = []
        self.colunas = COLUNAS
        self.numerar = False         # nas páginas de álbum, a 1ª coluna é o número da faixa

    def definir(self, faixas, numerar=False, colunas=None):
        self.beginResetModel()
        self.faixas = list(faixas)
        self.numerar = numerar
        self.colunas = colunas or COLUNAS
        self.endResetModel()

    def rowCount(self, i=QModelIndex()):
        return 0 if i.isValid() else len(self.faixas)

    def columnCount(self, i=QModelIndex()):
        return len(self.colunas) + 1

    def headerData(self, s, o, papel=Qt.DisplayRole):
        if o == Qt.Horizontal and papel == Qt.DisplayRole:
            return '' if s == 0 else self.colunas[s - 1][1]
        return None

    def data(self, i, papel=Qt.DisplayRole):
        x = self.faixas[i.row()]
        col = i.column()
        tocando = self.j.ctl.atual is not None and self.j.ctl.atual['caminho'] == x['caminho']
        if papel == Qt.DisplayRole:
            if col == 0:
                return '' if tocando else (str(x.get('faixa') or '') if self.numerar else '')
            k = self.colunas[col - 1][0]
            return tempo(x.get('duracao', 0)) if k == 'duracao' else x.get(k, '')
        if papel == Qt.UserRole:          # para ordenar
            if col == 0:
                return x.get('faixa', 0)
            k = self.colunas[col - 1][0]
            v = x.get(k, '')
            return v if k == 'duracao' else sem_acento(str(v))
        if papel == Qt.DecorationRole and col == 0 and tocando:
            return QIcon(simbolo('alto', VERMELHO, 14))
        if papel == Qt.ForegroundRole and tocando and col == 1:
            return VERMELHO
        if papel == Qt.TextAlignmentRole and (col == 0 or self.colunas[col - 1][0] == 'duracao'):
            return int(Qt.AlignRight | Qt.AlignVCenter)
        return None


class TabelaMusicas(QTableView):
    tocar = pyqtSignal(list, int)

    def __init__(self, janela):
        super().__init__()
        self.j = janela
        self.modelo = ModeloMusicas(janela)
        self.proxy = QSortFilterProxyModel()
        self.proxy.setSourceModel(self.modelo)
        self.proxy.setSortRole(Qt.UserRole)
        self.setModel(self.proxy)
        self.setSortingEnabled(True)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setShowGrid(False)
        self.setAlternatingRowColors(True)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(28)
        self.horizontalHeader().setHighlightSections(False)
        self.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setFrameShape(QFrame.NoFrame)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.doubleClicked.connect(self._duplo)
        self.setDragEnabled(False)

    def definir(self, faixas, numerar=False, colunas=None, ordenar=True):
        self.modelo.definir(faixas, numerar, colunas)
        h = self.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.Fixed)
        self.setColumnWidth(0, 36)
        for c in range(1, self.modelo.columnCount()):
            k = self.modelo.colunas[c - 1][0]
            h.setSectionResizeMode(c, QHeaderView.Fixed if k == 'duracao' else QHeaderView.Stretch)
            if k == 'duracao':
                self.setColumnWidth(c, 70)
        if not ordenar:
            self.setSortingEnabled(False)
            self.proxy.sort(-1)
        else:
            self.setSortingEnabled(True)
            self.sortByColumn(1, Qt.AscendingOrder)        # começa sempre por Título, A–Z

    def faixas_visiveis(self):
        return [self.modelo.faixas[self.proxy.mapToSource(self.proxy.index(r, 0)).row()]
                for r in range(self.proxy.rowCount())]

    def selecionadas(self):
        linhas = sorted({i.row() for i in self.selectionModel().selectedRows()})
        return [self.modelo.faixas[self.proxy.mapToSource(self.proxy.index(r, 0)).row()] for r in linhas]

    def _duplo(self, i):
        self.tocar.emit(self.faixas_visiveis(), i.row())

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and self.currentIndex().isValid():
            self._duplo(self.currentIndex())
            return
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self.selecionadas():
            self.j.apagar(self.selecionadas())
            return
        super().keyPressEvent(e)

    def _menu(self, pos):
        i = self.indexAt(pos)
        if not i.isValid():
            return
        if not self.selectionModel().isRowSelected(i.row(), QModelIndex()):
            self.selectRow(i.row())
        self.j.menu_faixas(self.selecionadas(), self.viewport().mapToGlobal(pos),
                           tocar=lambda: self._duplo(i))

    def atualizar(self):
        self.viewport().update()


class GradeAlbuns(QListWidget):
    aberto = pyqtSignal(dict)

    def __init__(self, janela, tam=168):
        super().__init__()
        self.j = janela
        self.tam = tam
        self.setViewMode(QListWidget.IconMode)
        self.setResizeMode(QListWidget.Adjust)
        self.setMovement(QListWidget.Static)
        self.setSpacing(10)
        self.setUniformItemSizes(True)
        self.setGridSize(QSize(tam + 26, tam + 56))
        self.setIconSize(QSize(tam, tam))
        self.setFrameShape(QFrame.NoFrame)
        self.setItemDelegate(DelegadoAlbum(self))
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.itemActivated.connect(lambda it: self.aberto.emit(it.data(Qt.UserRole)))
        self.itemClicked.connect(lambda it: self.aberto.emit(it.data(Qt.UserRole)))
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.setMouseTracking(True)

    def definir(self, albuns):
        self.clear()
        for a in albuns:
            it = QListWidgetItem(a['album'])
            it.setData(Qt.UserRole, a)
            it.setToolTip(f'{a["album"]} — {a["artista"]}')
            self.addItem(it)

    def _menu(self, pos):
        it = self.itemAt(pos)
        if it:
            a = it.data(Qt.UserRole)
            self.j.menu_faixas(a['faixas'], self.viewport().mapToGlobal(pos),
                               tocar=lambda: self.j.ctl.tocar_lista(a['faixas'], 0, False))


class DelegadoAlbum(QStyledItemDelegate):
    def __init__(self, grade):
        super().__init__(grade)
        self.g = grade

    def sizeHint(self, op, i):
        return QSize(self.g.tam + 20, self.g.tam + 50)

    def paint(self, p, op, i):
        a = i.data(Qt.UserRole)
        c = cores()
        r = op.rect
        t = self.g.tam
        x = r.left() + (r.width() - t) // 2
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawPixmap(x, r.top() + 2, capa(a.get('capa', ''), t))
        if op.state & QStyle.State_MouseOver:
            cam = QPainterPath()
            cam.addRoundedRect(QRectF(x, r.top() + 2, t, t), t * 0.05, t * 0.05)
            p.fillPath(cam, QColor(0, 0, 0, 40))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 235))
            p.drawEllipse(QPointF(x + 22, r.top() + t - 18), 14, 14)
            p.drawPixmap(x + 14, r.top() + t - 26, simbolo('play', VERMELHO, 16))
        f = QFont(op.font)
        f.setPixelSize(12)
        f.setBold(True)
        p.setFont(f)
        p.setPen(c['texto'])
        fm = QFontMetrics(f)
        p.drawText(QRect(x, r.top() + t + 6, t, 16), Qt.AlignLeft | Qt.AlignVCenter, fm.elidedText(a['album'], Qt.ElideRight, t))
        f.setBold(False)
        p.setFont(f)
        p.setPen(c['sub'])
        p.drawText(QRect(x, r.top() + t + 22, t, 16), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(f).elidedText(a['artista'], Qt.ElideRight, t))
        p.restore()


# ---------------------------------------------------------------- páginas
class PaginaAlbum(QWidget):
    """Capa grande, nome, artista, gênero · ano, Reproduzir / Aleatório e as faixas."""

    def __init__(self, janela):
        super().__init__()
        self.j = janela
        self.album = None
        v = QVBoxLayout(self)
        v.setContentsMargins(28, 24, 28, 12)
        v.setSpacing(18)
        cab = QHBoxLayout()
        cab.setSpacing(24)
        self.img = QLabel()
        self.img.setFixedSize(220, 220)
        cab.addWidget(self.img, 0, Qt.AlignTop)
        info = QVBoxLayout()
        info.setSpacing(4)
        info.addStretch(1)
        self.nome = QLabel()
        self.nome.setWordWrap(True)
        self.artista = QLabel()
        self.detalhe = QLabel()
        for w in (self.nome, self.artista, self.detalhe):
            info.addWidget(w)
        info.addSpacing(12)
        bts = QHBoxLayout()
        self.b_tocar = QPushButton('  Reproduzir')
        self.b_tocar.setObjectName('vermelho')
        self.b_aleat = QPushButton('  Aleatório')
        self.b_aleat.setObjectName('vermelho')
        for b, n in ((self.b_tocar, 'play'), (self.b_aleat, 'aleatorio')):
            b.setIcon(QIcon(simbolo(n, QColor(255, 255, 255), 16)))
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(32)
            b.setMinimumWidth(132)
            bts.addWidget(b)
        bts.addStretch(1)
        self.b_tocar.clicked.connect(lambda: self.tocar(False))
        self.b_aleat.clicked.connect(lambda: self.tocar(True))
        info.addLayout(bts)
        cab.addLayout(info, 1)
        v.addLayout(cab)
        self.tabela = TabelaMusicas(janela)
        self.tabela.tocar.connect(lambda fs, i: janela.ctl.tocar_lista(fs, i, False))
        v.addWidget(self.tabela, 1)
        self.rodape = QLabel()
        v.addWidget(self.rodape)

    def definir(self, album, colunas=None, titulo=None, sub=None, ordenar=False):
        self.album = album
        c = cores()
        self.img.setPixmap(capa(album.get('capa', ''), 220))
        self.nome.setText(titulo or album['album'])
        self.nome.setStyleSheet(f'font-size: 26px; font-weight: 700; color: {css(c["texto"])};')
        self.artista.setText(sub if sub is not None else album['artista'])
        self.artista.setStyleSheet(f'font-size: 20px; color: {css(VERMELHO)};')
        det = ' · '.join(x for x in (album.get('genero', '').upper(), album.get('ano', '')) if x)
        self.detalhe.setText(det)
        self.detalhe.setStyleSheet(f'font-size: 11px; font-weight: 600; color: {css(c["sub"])};')
        fs = album['faixas']
        self.tabela.definir(fs, numerar=colunas is None,
                            colunas=colunas or [('titulo', 'Título'), ('duracao', 'Duração')], ordenar=ordenar)
        total = sum(x.get('duracao', 0) for x in fs)
        mins = int(round(total / 60))
        self.rodape.setText(f'{len(fs)} música{"s" if len(fs) != 1 else ""}, {mins} minuto{"s" if mins != 1 else ""}')
        self.rodape.setStyleSheet(f'color: {css(c["sub"])}; font-size: 12px;')
        for b in (self.b_tocar, self.b_aleat):
            b.setEnabled(bool(fs))

    def tocar(self, aleatorio):
        fs = self.album['faixas']
        if fs:
            self.j.ctl.tocar_lista(fs, random.randrange(len(fs)) if aleatorio else 0, aleatorio)
            self.j.atualizar_botoes()


class PaginaArtistas(QWidget):
    def __init__(self, janela):
        super().__init__()
        self.j = janela
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        sp = QSplitter()
        self.lista = QListWidget()
        self.lista.setFrameShape(QFrame.NoFrame)
        self.lista.setObjectName('artistas')
        self.lista.currentItemChanged.connect(lambda it, _: it and self.mostrar(it.text()))
        self.grade = GradeAlbuns(janela, 150)
        self.grade.aberto.connect(janela.abrir_album)
        self.titulo = QLabel()
        dir_ = QWidget()
        dv = QVBoxLayout(dir_)
        dv.setContentsMargins(24, 18, 12, 0)
        dv.addWidget(self.titulo)
        dv.addWidget(self.grade, 1)
        sp.addWidget(self.lista)
        sp.addWidget(dir_)
        sp.setSizes([220, 700])
        sp.setChildrenCollapsible(False)
        h.addWidget(sp)

    def definir(self):
        atual = self.lista.currentItem().text() if self.lista.currentItem() else None
        self.lista.clear()
        for a in self.j.bib.artistas():
            self.lista.addItem(a)
        itens = self.lista.findItems(atual, Qt.MatchExactly) if atual else []
        self.lista.setCurrentItem(itens[0] if itens else self.lista.item(0))

    def mostrar(self, artista):
        self.titulo.setText(artista)
        self.titulo.setStyleSheet(f'font-size: 22px; font-weight: 700; color: {css(cores()["texto"])};')
        self.grade.definir([a for a in self.j.bib.albuns() if a['artista'] == artista])


class PaginaVazia(QWidget):
    def __init__(self, janela):
        super().__init__()
        v = QVBoxLayout(self)
        v.addStretch(2)
        self.icone = QLabel()
        self.icone.setAlignment(Qt.AlignCenter)
        v.addWidget(self.icone)
        self.titulo = QLabel('Adicione músicas à sua biblioteca')
        self.titulo.setAlignment(Qt.AlignCenter)
        v.addWidget(self.titulo)
        self.texto = QLabel(f'Arraste arquivos ou pastas de música para esta janela,\n'
                            f'ou coloque-os em {pasta_musica()}.')
        self.texto.setAlignment(Qt.AlignCenter)
        v.addWidget(self.texto)
        self.botao = QPushButton('Adicionar à Biblioteca…')
        self.botao.setObjectName('vermelho')
        self.botao.setFixedWidth(210)
        self.botao.setCursor(Qt.PointingHandCursor)
        self.botao.clicked.connect(janela.escolher_importar)
        v.addWidget(self.botao, 0, Qt.AlignCenter)
        v.addStretch(3)

    def estilo(self):
        c = cores()
        self.icone.setPixmap(simbolo('nota', VERMELHO, 64))
        self.titulo.setStyleSheet(f'font-size: 20px; font-weight: 700; color: {css(c["texto"])};')
        self.texto.setStyleSheet(f'font-size: 13px; color: {css(c["sub"])};')


# ---------------------------------------------------------------- janela
class Musica(QMainWindow):
    def __init__(self, tocador=None):
        super().__init__()
        self.setWindowTitle('Música')
        self.resize(1180, 760)
        self.setMinimumSize(820, 520)
        self.setAcceptDrops(True)
        self.bib = Biblioteca()
        self.ctl = Controle(tocador or Tocador(self))
        self.arq_playlists = os.path.join(pasta_config(), 'playlists.json')
        self.arq_estado = os.path.join(pasta_config(), 'estado.json')
        self.playlists = self._ler(self.arq_playlists, [])
        estado = self._ler(self.arq_estado, {})
        self.ctl.repetir = estado.get('repetir', 'nao')
        self.ctl.aleatorio = bool(estado.get('aleatorio', False))
        self.ctl.set_volume(estado.get('volume', 70))
        self.secao = 'albuns'
        self.mpris = None
        self._montar()
        self.ctl.mudou_faixa.connect(self._faixa_mudou)
        self.ctl.mudou_estado.connect(lambda _: self.atualizar_botoes())
        self.ctl.progresso.connect(self.visor.prog)
        self.ctl.t.erro.connect(self._erro_som)
        self.carregar(varrer=False)
        QTimer.singleShot(150, lambda: self.carregar(varrer=True))      # cache primeiro, depois confere a pasta

    @staticmethod
    def _ler(arq, padrao):
        try:
            with open(arq) as f:
                return json.load(f)
        except (OSError, ValueError):
            return padrao

    def _gravar(self, arq, dados):
        tmp = arq + '.tmp'
        with open(tmp, 'w') as f:
            json.dump(dados, f, indent=1, ensure_ascii=False)
        os.replace(tmp, arq)

    def gravar_estado(self):
        self._gravar(self.arq_estado, {'repetir': self.ctl.repetir, 'aleatorio': self.ctl.aleatorio,
                                       'volume': self.ctl.volume})

    # ---------- montagem
    def _montar(self):
        central = QWidget()
        v = QVBoxLayout(central)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        barra = QWidget()
        barra.setObjectName('barra')
        barra.setAttribute(Qt.WA_StyledBackground, True)
        barra.setFixedHeight(62)
        h = QHBoxLayout(barra)
        h.setContentsMargins(14, 8, 14, 8)
        h.setSpacing(2)
        self.b_aleat = Botao('aleatorio', 16, 'Aleatório')
        self.b_ant = Botao('ant', 20, 'Anterior (⌘←)')
        self.b_tocar = Botao('play', 24, 'Reproduzir (Espaço)')
        self.b_prox = Botao('prox', 20, 'Próxima (⌘→)')
        self.b_rep = Botao('repetir', 16, 'Repetir')
        self.b_aleat.clicado.connect(lambda: (self.ctl.set_aleatorio(not self.ctl.aleatorio), self.atualizar_botoes()))
        self.b_ant.clicado.connect(self.ctl.anterior)
        self.b_tocar.clicado.connect(self.reproduzir)
        self.b_prox.clicado.connect(self.ctl.proxima)
        self.b_rep.clicado.connect(self.ciclo_repetir)
        for b in (self.b_aleat, self.b_ant, self.b_tocar, self.b_prox, self.b_rep):
            h.addWidget(b)
        h.addStretch(1)
        self.visor = Visor()
        self.visor.buscar.connect(self.ctl.buscar)
        self.visor.clicado.connect(self.mostrar_atual)
        h.addWidget(self.visor, 4)
        h.addStretch(1)
        self.ic_vol = QLabel()
        h.addWidget(self.ic_vol)
        self.vol = Volume()
        self.vol.valor = self.ctl.volume
        self.vol.mudou.connect(self.mudar_volume)
        h.addWidget(self.vol)
        self.b_fila = Botao('fila', 16, 'Próximas')
        self.b_fila.clicado.connect(self.mostrar_fila)
        h.addWidget(self.b_fila)
        v.addWidget(barra)
        corpo = QSplitter()
        corpo.setHandleWidth(1)
        corpo.setChildrenCollapsible(False)
        lado = QWidget()
        lado.setObjectName('lateral')
        lado.setAttribute(Qt.WA_StyledBackground, True)
        lv = QVBoxLayout(lado)
        lv.setContentsMargins(10, 12, 10, 10)
        lv.setSpacing(8)
        self.busca = QLineEdit()
        self.busca.setPlaceholderText('Buscar')
        self.busca.setClearButtonEnabled(True)
        self.busca.setObjectName('busca')
        self.busca.textChanged.connect(self.buscar)
        lv.addWidget(self.busca)
        self.lado = QListWidget()
        self.lado.setObjectName('secoes')
        self.lado.setFrameShape(QFrame.NoFrame)
        self.lado.setIconSize(QSize(18, 18))
        self.lado.currentItemChanged.connect(self._secao_escolhida)
        self.lado.setContextMenuPolicy(Qt.CustomContextMenu)
        self.lado.customContextMenuRequested.connect(self._menu_lado)
        self.lado.itemDoubleClicked.connect(self._renomear_item)
        lv.addWidget(self.lado, 1)
        lado.setMinimumWidth(190)
        lado.setMaximumWidth(300)
        corpo.addWidget(lado)
        self.paginas = QStackedWidget()
        self.p_vazia = PaginaVazia(self)
        self.p_grade = QWidget()
        gv = QVBoxLayout(self.p_grade)
        gv.setContentsMargins(24, 18, 12, 0)
        self.t_grade = QLabel()
        gv.addWidget(self.t_grade)
        self.grade = GradeAlbuns(self)
        self.grade.aberto.connect(self.abrir_album)
        gv.addWidget(self.grade, 1)
        self.p_musicas = QWidget()
        mv = QVBoxLayout(self.p_musicas)
        mv.setContentsMargins(0, 0, 0, 0)
        self.t_musicas = QLabel()
        self.t_musicas.setContentsMargins(24, 18, 0, 8)
        mv.addWidget(self.t_musicas)
        self.tabela = TabelaMusicas(self)
        self.tabela.tocar.connect(lambda fs, i: self.ctl.tocar_lista(fs, i))
        mv.addWidget(self.tabela, 1)
        self.p_album = PaginaAlbum(self)
        self.p_artistas = PaginaArtistas(self)
        for w in (self.p_vazia, self.p_grade, self.p_musicas, self.p_album, self.p_artistas):
            self.paginas.addWidget(w)
        corpo.addWidget(self.paginas)
        corpo.setSizes([220, 960])
        v.addWidget(corpo, 1)
        self.setCentralWidget(central)
        self._menus()
        self._estilo()
        self.atualizar_botoes()

    def _menus(self):
        def acao(menu, nome, atalho, f):
            a = QAction(nome, self)
            if atalho:
                a.setShortcuts([QKeySequence(x) for x in (atalho if isinstance(atalho, (list, tuple)) else [atalho])])
                a.setShortcutContext(Qt.WindowShortcut)
            a.triggered.connect(f)
            menu.addAction(a)
            self.addAction(a)
            return a
        m = self.menuBar().addMenu('Arquivo')
        acao(m, 'Nova Playlist', 'Ctrl+N', lambda: self.nova_playlist())
        m.addSeparator()
        acao(m, 'Adicionar à Biblioteca…', 'Ctrl+O', self.escolher_importar)
        acao(m, marca.texto('Mostrar a Pasta de Música {no:finder}'), None,
             lambda: subprocess.Popen(['arquivos', pasta_musica()], stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL) if shutil.which('arquivos') else None)
        m.addSeparator()
        acao(m, 'Sair da Música', 'Ctrl+Q', self.close)
        m = self.menuBar().addMenu('Editar')
        acao(m, 'Buscar', 'Ctrl+F', lambda: (self.busca.setFocus(), self.busca.selectAll()))
        m = self.menuBar().addMenu('Controles')
        self.a_tocar = acao(m, 'Reproduzir', 'Space', self.reproduzir)
        acao(m, 'Próxima', ['Ctrl+Right', 'End'], self.ctl.proxima)
        acao(m, 'Anterior', ['Ctrl+Left', 'Home'], self.ctl.anterior)
        m.addSeparator()
        acao(m, 'Aumentar Volume', ['Ctrl+Up', 'Ctrl+Home'], lambda: self.mudar_volume(self.ctl.volume + 10))
        acao(m, 'Diminuir Volume', ['Ctrl+Down', 'Ctrl+End'], lambda: self.mudar_volume(self.ctl.volume - 10))
        m.addSeparator()
        acao(m, 'Aleatório', None, lambda: (self.ctl.set_aleatorio(not self.ctl.aleatorio), self.atualizar_botoes()))
        acao(m, 'Repetir', None, self.ciclo_repetir)
        acao(m, 'Ir para a Música Atual', 'Ctrl+L', self.mostrar_atual)
        m = self.menuBar().addMenu('Janela')
        acao(m, 'Minimizar', 'Ctrl+M', self.showMinimized)
        acao(m, 'Fechar', 'Ctrl+W', self.close)

    def _estilo(self):
        c = cores()
        self.setStyleSheet(f"""
            QMainWindow, QStackedWidget, QStackedWidget > QWidget {{ background: {css(c['fundo'])}; }}
            QWidget#barra {{ background: {css(c['barra'])}; border-bottom: 1px solid {css(c['linha'])}; }}
            QWidget#lateral {{ background: {css(c['lateral'])}; }}
            QListWidget#secoes, QListWidget#artistas {{ background: transparent; color: {css(c['texto'])};
                font-size: 13px; outline: none; }}
            QListWidget#secoes::item, QListWidget#artistas::item {{ padding: 4px 6px; border-radius: 6px; }}
            QListWidget#secoes::item:selected, QListWidget#artistas::item:selected {{ background: {css(c['sel'])};
                color: {css(c['texto'])}; }}
            QListWidget#artistas {{ background: {css(c['lateral'])}; }}
            QLineEdit#busca {{ background: {css(c['sel'])}; border: none; border-radius: 7px; padding: 5px 8px;
                color: {css(c['texto'])}; font-size: 13px; }}
            QListWidget {{ background: transparent; color: {css(c['texto'])}; }}
            QTableView {{ background: {css(c['fundo'])}; alternate-background-color: {css(c['zebra'])};
                color: {css(c['texto'])}; selection-background-color: {css(VERMELHO)}; selection-color: white;
                font-size: 13px; outline: none; }}
            QHeaderView::section {{ background: {css(c['fundo'])}; color: {css(c['sub'])}; border: none;
                border-bottom: 1px solid {css(c['linha'])}; padding: 4px 6px; font-size: 11px; font-weight: 600; }}
            QPushButton#vermelho {{ background: {css(VERMELHO)}; color: white; border: none; border-radius: 7px;
                padding: 4px 16px; font-weight: 600; font-size: 13px; }}
            QPushButton#vermelho:disabled {{ background: {css(c['linha'])}; }}
            QSplitter::handle {{ background: {css(c['linha'])}; }}
        """)
        for t in (self.t_grade, self.t_musicas):
            t.setStyleSheet(f'font-size: 26px; font-weight: 700; color: {css(c["texto"])};')
        self.ic_vol.setPixmap(simbolo('alto', c['sub'], 14))
        self.p_vazia.estilo()
        self._encher_lado()

    def changeEvent(self, e):
        if e.type() in (QEvent.PaletteChange, QEvent.ApplicationPaletteChange) and not getattr(self, '_estilando', 0):
            self._estilando = 1
            _CAPAS.clear()
            self._estilo()
            self._estilando = 0
        super().changeEvent(e)

    # ---------- barra lateral
    SECOES = [('recentes', 'Adicionados Recentemente', 'relogio'), ('artistas', 'Artistas', 'microfone'),
              ('albuns', 'Álbuns', 'album'), ('musicas', 'Músicas', 'musicas')]

    def _encher_lado(self):
        self.lado.blockSignals(True)
        self.lado.clear()

        def titulo(t):
            it = QListWidgetItem(t)
            it.setFlags(Qt.NoItemFlags)
            f = it.font()
            f.setPointSizeF(f.pointSizeF() * 0.85)
            f.setBold(True)
            it.setFont(f)
            it.setForeground(cores()['sub'])
            self.lado.addItem(it)
        titulo('Biblioteca')
        for k, nome, ic in self.SECOES:
            it = QListWidgetItem(QIcon(simbolo(ic, VERMELHO, 18)), nome)
            it.setData(Qt.UserRole, k)
            self.lado.addItem(it)
        titulo('Playlists')
        for i, pl in enumerate(self.playlists):
            it = QListWidgetItem(QIcon(simbolo('playlist', VERMELHO, 18)), pl['nome'])
            it.setData(Qt.UserRole, f'pl:{i}')
            it.setFlags(it.flags() | Qt.ItemIsDropEnabled)
            self.lado.addItem(it)
        it = QListWidgetItem(QIcon(simbolo('mais', cores()['sub'], 18)), 'Nova Playlist')
        it.setData(Qt.UserRole, 'nova')
        it.setForeground(cores()['sub'])
        self.lado.addItem(it)
        self.lado.blockSignals(False)
        self._marcar_secao(self.secao)

    def _marcar_secao(self, k):
        for r in range(self.lado.count()):
            if self.lado.item(r).data(Qt.UserRole) == k:
                self.lado.blockSignals(True)
                self.lado.setCurrentRow(r)
                self.lado.blockSignals(False)
                return

    def _secao_escolhida(self, it, _):
        if it is None:
            return
        k = it.data(Qt.UserRole)
        if k == 'nova':
            self.nova_playlist()
            return
        if k:
            self.busca.blockSignals(True)
            self.busca.clear()
            self.busca.blockSignals(False)
            self.mostrar(k)

    def _menu_lado(self, pos):
        it = self.lado.itemAt(pos)
        if not it or not str(it.data(Qt.UserRole) or '').startswith('pl:'):
            return
        i = int(it.data(Qt.UserRole)[3:])
        m = QMenu(self)
        m.addAction('Reproduzir', lambda: self.ctl.tocar_lista(self._faixas_da_playlist(i), 0))
        m.addAction('Renomear', lambda: self.renomear_playlist(i))
        m.addSeparator()
        m.addAction('Apagar Playlist', lambda: self.apagar_playlist(i))
        self.menu_aberto = m
        m.popup(self.lado.viewport().mapToGlobal(pos))

    def _renomear_item(self, it):
        k = str(it.data(Qt.UserRole) or '')
        if k.startswith('pl:'):
            self.renomear_playlist(int(k[3:]))

    # ---------- conteúdo
    def carregar(self, varrer=True):
        if varrer:
            self.bib.varrer()
        else:
            try:
                with open(self.bib.arq_cache) as f:
                    c = json.load(f)
                if c.get('versao') == VERSAO_CACHE:
                    self.bib.faixas = [x for x in c.get('faixas', []) if os.path.exists(x['caminho'])]
            except (OSError, ValueError):
                pass
        self.mostrar(self.secao, manter=True)

    def mostrar(self, k, manter=False):
        self.secao = k
        self._marcar_secao(k)
        if not self.bib.faixas and not str(k).startswith('pl:'):
            self.paginas.setCurrentWidget(self.p_vazia)
            return
        if k == 'albuns':
            self.t_grade.setText('Álbuns')
            self.grade.definir(self.bib.albuns())
            self.paginas.setCurrentWidget(self.p_grade)
        elif k == 'recentes':
            self.t_grade.setText('Adicionados Recentemente')
            self.grade.definir(sorted(self.bib.albuns(), key=lambda a: -a['adicionado'])[:60])
            self.paginas.setCurrentWidget(self.p_grade)
        elif k == 'musicas':
            self.t_musicas.setText('Músicas')
            fs = sorted(self.bib.faixas, key=lambda x: sem_acento(x['titulo']))
            self.tabela.definir(fs)
            self.paginas.setCurrentWidget(self.p_musicas)
        elif k == 'artistas':
            self.p_artistas.definir()
            self.paginas.setCurrentWidget(self.p_artistas)
        elif str(k).startswith('pl:'):
            i = int(k[3:])
            if i >= len(self.playlists):
                self.mostrar('albuns')
                return
            pl = self.playlists[i]
            fs = self._faixas_da_playlist(i)
            album = {'album': pl['nome'], 'artista': '', 'faixas': fs, 'capa': fs[0].get('capa', '') if fs else '',
                     'genero': '', 'ano': ''}
            self.p_album.definir(album, colunas=[('titulo', 'Título'), ('artista', 'Artista'), ('album', 'Álbum'),
                                                 ('duracao', 'Duração')],
                                 sub=f'Playlist · {len(fs)} música{"s" if len(fs) != 1 else ""}', ordenar=False)
            self.paginas.setCurrentWidget(self.p_album)

    def abrir_album(self, a):
        # pega o álbum atualizado da biblioteca (a grade pode ter um dict antigo)
        for x in self.bib.albuns():
            if (x['artista'], x['album']) == (a['artista'], a['album']):
                a = x
                break
        self.p_album.definir(a)
        self.paginas.setCurrentWidget(self.p_album)
        self.album_aberto = a

    def buscar(self, texto):
        if not texto.strip():
            self.mostrar(self.secao if not self.secao == 'busca' else 'albuns')
            return
        fs = self.bib.buscar(texto)
        self.t_musicas.setText(f'Resultados para “{texto.strip()}”')
        self.tabela.definir(fs)
        self.paginas.setCurrentWidget(self.p_musicas)

    # ---------- reprodução
    def reproduzir(self):
        if self.ctl.alternar():
            return
        pg = self.paginas.currentWidget()
        if pg is self.p_album and self.p_album.album and self.p_album.album['faixas']:
            self.ctl.tocar_lista(self.p_album.album['faixas'], 0)
        elif pg is self.p_musicas and self.tabela.faixas_visiveis():
            self.ctl.tocar_lista(self.tabela.faixas_visiveis(), max(0, self.tabela.currentIndex().row()))
        elif self.bib.faixas:
            al = self.bib.albuns()
            self.ctl.tocar_lista(al[0]['faixas'], 0)

    def ciclo_repetir(self):
        self.ctl.repetir = {'nao': 'todas', 'todas': 'uma', 'uma': 'nao'}[self.ctl.repetir]
        self.atualizar_botoes()

    def mudar_volume(self, v):
        self.ctl.set_volume(v)
        self.vol.valor = self.ctl.volume
        self.vol.update()
        self.gravar_estado()
        self._avisar_mpris()

    def atualizar_botoes(self):
        self.b_tocar.nome = 'pausa' if self.ctl.esta_tocando else 'play'
        self.b_tocar.setToolTip('Pausar (Espaço)' if self.ctl.esta_tocando else 'Reproduzir (Espaço)')
        if hasattr(self, 'a_tocar'):
            self.a_tocar.setText('Pausar' if self.ctl.esta_tocando else 'Reproduzir')
        self.b_aleat.ativo = self.ctl.aleatorio
        self.b_rep.ativo = self.ctl.repetir != 'nao'
        self.b_rep.nome = 'repetir1' if self.ctl.repetir == 'uma' else 'repetir'
        tem = self.ctl.atual is not None
        self.b_ant.setEnabled(tem)
        self.b_prox.setEnabled(tem)
        for b in (self.b_tocar, self.b_aleat, self.b_rep, self.b_ant, self.b_prox):
            b.update()
        self.gravar_estado()
        self._avisar_mpris()

    def _faixa_mudou(self, x):
        self.visor.definir(x)
        self.setWindowTitle(f'{x["titulo"]} — {x["artista"]}' if x else 'Música')
        for t in (self.tabela, self.p_album.tabela):
            t.atualizar()
        self.atualizar_botoes()

    def _avisar_mpris(self):
        if self.mpris:
            try:
                self.mpris.avisar()
            except Exception:
                pass

    def _erro_som(self, msg):
        x = self.ctl.atual
        if x and not os.path.exists(x['caminho']):
            self.ctl.proxima()

    def mostrar_atual(self):
        x = self.ctl.atual
        if not x:
            return
        for a in self.bib.albuns():
            if any(f['caminho'] == x['caminho'] for f in a['faixas']):
                self.abrir_album(a)
                return

    def mostrar_fila(self):
        m = QMenu(self)
        prox = self.ctl.proximas()
        cab = m.addAction('Próximas' if prox else 'Nada na fila')
        cab.setEnabled(False)
        for k, x in enumerate(prox[:25]):
            a = m.addAction(QIcon(capa(x.get('capa', ''), 32)), f'{x["titulo"]}  —  {x["artista"]}')
            a.triggered.connect(lambda _=False, k=k: self._pular_para(k))
        if len(prox) > 25:
            m.addAction(f'… e mais {len(prox) - 25}').setEnabled(False)
        self.menu_fila = m
        m.popup(self.b_fila.mapToGlobal(QPoint(0, self.b_fila.height())))

    def _pular_para(self, k):
        self.ctl.i += k + 1
        self.ctl._carregar()

    # ---------- menu das faixas
    def menu_faixas(self, faixas, pos, tocar=None):
        if not faixas:
            return
        m = QMenu(self)
        if tocar:
            m.addAction('Reproduzir', tocar)
        m.addAction('Reproduzir em Seguida', lambda: self.ctl.em_seguida(faixas))
        sub = m.addMenu('Adicionar à Playlist')
        sub.addAction('Nova Playlist…', lambda: self.nova_playlist(faixas))
        if self.playlists:
            sub.addSeparator()
        for i, pl in enumerate(self.playlists):
            sub.addAction(pl['nome'], lambda i=i: self.adicionar_na_playlist(i, faixas))
        m.addSeparator()
        m.addAction(marca.texto('Mostrar {no:finder}'), lambda: subprocess.Popen(
            ['arquivos', os.path.dirname(faixas[0]['caminho'])], stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL) if shutil.which('arquivos') else None)
        if self.secao.startswith('pl:') and self.paginas.currentWidget() is self.p_album:
            m.addAction('Remover da Playlist', lambda: self.remover_da_playlist(int(self.secao[3:]), faixas))
        m.addAction('Apagar da Biblioteca…', lambda: self.apagar(faixas))
        self.menu_aberto = m
        m.popup(pos)

    # ---------- playlists
    def _gravar_playlists(self):
        self._gravar(self.arq_playlists, self.playlists)
        self._encher_lado()

    def _faixas_da_playlist(self, i):
        por = {x['caminho']: x for x in self.bib.faixas}
        return [por[c] for c in self.playlists[i]['faixas'] if c in por]

    def nova_playlist(self, faixas=None, nome=None):
        if nome is None:
            n = 1 + sum(1 for p in self.playlists if p['nome'].startswith('Playlist Sem Título'))
            nome, ok = QInputDialog.getText(self, 'Nova Playlist', 'Nome:', QLineEdit.Normal,
                                            'Playlist Sem Título' + (f' {n}' if n > 1 else ''))
            if not ok or not nome.strip():
                self._marcar_secao(self.secao)
                return None
        self.playlists.append({'nome': nome.strip(), 'faixas': [x['caminho'] for x in (faixas or [])]})
        self._gravar_playlists()
        k = f'pl:{len(self.playlists) - 1}'
        self.mostrar(k)
        return len(self.playlists) - 1

    def adicionar_na_playlist(self, i, faixas):
        pl = self.playlists[i]
        pl['faixas'] += [x['caminho'] for x in faixas]
        self._gravar_playlists()
        if self.secao == f'pl:{i}':
            self.mostrar(self.secao)

    def remover_da_playlist(self, i, faixas):
        tirar = {x['caminho'] for x in faixas}
        self.playlists[i]['faixas'] = [c for c in self.playlists[i]['faixas'] if c not in tirar]
        self._gravar_playlists()
        self.mostrar(f'pl:{i}')

    def renomear_playlist(self, i, nome=None):
        if nome is None:
            nome, ok = QInputDialog.getText(self, 'Renomear Playlist', 'Nome:', QLineEdit.Normal,
                                            self.playlists[i]['nome'])
            if not ok or not nome.strip():
                return
        self.playlists[i]['nome'] = nome.strip()
        self._gravar_playlists()
        if self.secao == f'pl:{i}':
            self.mostrar(self.secao)

    def apagar_playlist(self, i, confirmar=True):
        if confirmar and QMessageBox.question(self, 'Música', f'Apagar a playlist “{self.playlists[i]["nome"]}”?\n'
                                              'As músicas continuam na biblioteca.') != QMessageBox.Yes:
            return
        del self.playlists[i]
        self.secao = 'albuns'
        self._gravar_playlists()
        self.mostrar('albuns')

    # ---------- importar e apagar
    def escolher_importar(self):
        arqs, _ = QFileDialog.getOpenFileNames(self, 'Adicionar à Biblioteca', os.path.expanduser('~'),
                                               'Áudio (' + ' '.join('*' + e for e in EXTENSOES) + ')')
        if arqs:
            self.importar(arqs)

    def _expandir(self, caminhos):
        r = []
        for c in caminhos:
            if os.path.isdir(c):
                for d, _, ns in os.walk(c):
                    r += [os.path.join(d, n) for n in sorted(ns) if n.lower().endswith(EXTENSOES)]
            elif c.lower().endswith(EXTENSOES):
                r.append(c)
        return r

    def importar(self, caminhos):
        """Copia para ~/Música/Artista/Álbum (os que já estão lá ficam onde estão)."""
        raiz = os.path.realpath(pasta_musica())
        n = 0
        for c in self._expandir(caminhos):
            if os.path.realpath(c).startswith(raiz + os.sep):
                continue
            x = ler_faixa(c)
            dest = destino_importacao(x)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            if os.path.exists(dest):
                continue
            shutil.copy2(c, dest)
            capa_pasta = _capa_da_pasta(os.path.dirname(c))
            if capa_pasta and not _capa_da_pasta(os.path.dirname(dest)):
                shutil.copy2(capa_pasta, os.path.join(os.path.dirname(dest), os.path.basename(capa_pasta)))
            n += 1
        self.carregar(varrer=True)
        if n and self.secao not in ('albuns', 'recentes', 'musicas', 'artistas'):
            self.mostrar('recentes')
        return n

    def abrir_arquivos(self, caminhos):
        """Toca arquivos de fora da biblioteca, sem importar (como abrir pelo Finder)."""
        fs = [ler_faixa(c) for c in self._expandir(caminhos)]
        if fs:
            self.ctl.tocar_lista(fs, 0, False)

    def mover_para_lixeira(self, caminho):
        return subprocess.call(['kioclient5', 'move', caminho, 'trash:/'], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)

    def apagar(self, faixas, confirmar=True):
        if confirmar:
            q = QMessageBox(QMessageBox.Warning, 'Música',
                            f'Apagar {len(faixas)} música{"s" if len(faixas) != 1 else ""} da biblioteca?',
                            QMessageBox.NoButton, self)
            q.setInformativeText('Os arquivos vão para a Lixeira.')
            b = q.addButton('Mover para a Lixeira', QMessageBox.DestructiveRole)
            q.addButton('Cancelar', QMessageBox.RejectRole)
            q.exec_()
            if q.clickedButton() is not b:
                return
        tirar = set()
        for x in faixas:
            if self.ctl.atual and self.ctl.atual['caminho'] == x['caminho']:
                self.ctl.t.parar()
            self.mover_para_lixeira(x['caminho'])
            if not os.path.exists(x['caminho']):
                tirar.add(x['caminho'])
        self.bib.faixas = [x for x in self.bib.faixas if x['caminho'] not in tirar]
        self.bib.gravar_cache()
        self.mostrar(self.secao)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        cs = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if cs:
            e.acceptProposedAction()
            QTimer.singleShot(0, lambda: self.importar(cs))

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape and self.paginas.currentWidget() is self.p_album and \
                not self.secao.startswith('pl:'):
            self.mostrar(self.secao)
            return
        super().keyPressEvent(e)

    def closeEvent(self, e):
        self.gravar_estado()
        self.ctl.t.parar()
        super().closeEvent(e)


def main():
    if '--version' in sys.argv:
        print(f'macbook-musica {__version__}')
        return
    for k, v in (('XDG_CURRENT_DESKTOP', 'KDE'), ('KDE_FULL_SESSION', 'true'), ('KDE_SESSION_VERSION', '5')):
        os.environ.setdefault(k, v)
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    app = QApplication(sys.argv)
    __import__('importlib.util').util.find_spec('macmenu') and __import__('macmenu').instalar(app)  # menu de texto do Mac
    app.setApplicationName('Música')
    app.setDesktopFileName('macbook-musica')
    app.setWindowIcon(QIcon.fromTheme('music-app', QIcon.fromTheme('org.kde.elisa')))
    arqs = [a for a in sys.argv[1:] if not a.startswith('-')]
    arqs = [QUrl(a).toLocalFile() if a.startswith('file:') else a for a in arqs]
    # uma janela só: com a Música aberta, abrir um arquivo manda para ela pelo MPRIS
    global _LACO_DBUS
    try:
        from dbus.mainloop.pyqt5 import DBusQtMainLoop
        DBusQtMainLoop(set_as_default=True)  # tem de vir antes da 1ª conexão, senão o MPRIS não recebe chamadas
        _LACO_DBUS = True
    except Exception:
        pass
    try:
        import dbus
        bus = dbus.SessionBus()
        if bus.name_has_owner('org.mpris.MediaPlayer2.macbook_musica'):
            o = bus.get_object('org.mpris.MediaPlayer2.macbook_musica', '/org/mpris/MediaPlayer2')
            for a in arqs[:1]:
                o.OpenUri(QUrl.fromLocalFile(os.path.abspath(a)).toString(), dbus_interface='org.mpris.MediaPlayer2.Player')
            o.Raise(dbus_interface='org.mpris.MediaPlayer2')
            return
    except Exception:
        pass
    j = Musica()
    j.mpris = criar_mpris(j)
    j.show()
    j.grade.setFocus()
    if arqs:
        QTimer.singleShot(300, lambda: j.abrir_arquivos([os.path.abspath(a) for a in arqs]))
    sys.exit(app.exec_())


if __name__ == '__main__':
    main()
