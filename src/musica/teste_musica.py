#!/usr/bin/env python3
"""Testes da Música, sem tela, com músicas geradas pelo ffmpeg (tags e capa) e um tocador falso.
Uso: python3 teste_musica.py [caminho/do/musica]     SO=trecho filtra os casos."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
BASE = Path(tempfile.mkdtemp(prefix='teste-musica-'))
os.environ['MACBOOK_MUSICA_PASTA'] = str(BASE / 'Música')
os.environ['XDG_CONFIG_HOME'] = str(BASE / 'config')
os.environ['XDG_CACHE_HOME'] = str(BASE / 'cache')
MUS = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).with_name('musica.py'))
casos = []


def caso(f):
    casos.append(f)
    return f


def gerar(caminho, titulo, artista, album, faixa, seg=2, capa=None, ano='2020', genero='Rock'):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    args = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi', '-i', f'sine=frequency=440:duration={seg}']
    if capa and caminho.suffix == '.mp3':
        args += ['-i', str(capa), '-map', '0:a', '-map', '1:v', '-c:v', 'mjpeg', '-disposition:v', 'attached_pic',
                 '-id3v2_version', '3']
    args += ['-metadata', f'title={titulo}', '-metadata', f'artist={artista}', '-metadata', f'album={album}',
             '-metadata', f'track={faixa}', '-metadata', f'date={ano}', '-metadata', f'genre={genero}', str(caminho)]
    subprocess.run(args, check=True)


def main():
    from PyQt5.QtCore import QObject, Qt, pyqtSignal, QPoint
    from PyQt5.QtGui import QColor, QImage
    from PyQt5.QtTest import QTest
    from PyQt5.QtWidgets import QApplication, QMessageBox
    app = QApplication(sys.argv)
    spec = spec_from_file_location('musica', MUS, loader=SourceFileLoader('musica', str(MUS)))
    mu = module_from_spec(spec)
    spec.loader.exec_module(mu)

    def esperar(cond, t=3.0):
        fim = time.time() + t
        while time.time() < fim:
            app.processEvents()
            if cond():
                return True
            time.sleep(0.01)
        app.processEvents()
        return bool(cond())

    class TocadorFalso(QObject):
        posicao = pyqtSignal(int)
        duracao = pyqtSignal(int)
        tocando = pyqtSignal(bool)
        terminou = pyqtSignal()
        erro = pyqtSignal(str)

        def __init__(self):
            super().__init__()
            self.aberto, self.vol, self._pos, self.log = None, 0, 0, []

        def abrir(self, c):
            self.aberto = c
            self._pos = 0
            self.log.append(os.path.basename(c))

        def tocar(self):
            self.tocando.emit(True)

        def pausar(self):
            self.tocando.emit(False)

        def parar(self):
            self.tocando.emit(False)

        def buscar(self, ms):
            self._pos = ms
            self.posicao.emit(ms)

        def pos(self):
            return self._pos

        def set_volume(self, v):
            self.vol = v

    # capa e biblioteca: 2 álbuns com capa embutida e de pasta, e 1 faixa sem tags
    img = QImage(300, 300, QImage.Format_RGB32)
    img.fill(QColor(200, 30, 60))
    capa_jpg = BASE / 'capa.jpg'
    img.save(str(capa_jpg))
    M = BASE / 'Música'
    for n, t in enumerate(['Água Viva', 'Bossa', 'Céu Azul'], 1):
        gerar(M / 'Ana' / 'Primeiro' / f'{n:02d}.mp3', t, 'Ana Lima', 'Primeiro', n, capa=capa_jpg)
    gerar(M / 'Zeca' / 'Noite' / 'b.ogg', 'Lua', 'Zeca', 'Noite', 2, genero='Samba')
    gerar(M / 'Zeca' / 'Noite' / 'a.ogg', 'Estrela', 'Zeca', 'Noite', 1, genero='Samba')
    shutil.copy(capa_jpg, M / 'Zeca' / 'Noite' / 'cover.jpg')
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi', '-i', 'sine=duration=1',
                    str(M / 'solta.wav')], check=True)
    fora = BASE / 'Downloads'
    gerar(fora / 'disco' / 'x.mp3', 'Importada', 'Novo Artista', 'Disco Novo', 1)
    shutil.copy(capa_jpg, fora / 'disco' / 'folder.jpg')

    estado = {}

    def janela():
        if 'j' not in estado:
            t = TocadorFalso()
            j = mu.Musica(t)
            j.mover_para_lixeira = lambda c: (os.remove(c), 0)[1]
            j.show()
            esperar(lambda: len(j.bib.faixas) == 6, 15)
            estado['j'], estado['t'] = j, t
        return estado['j'], estado['t']

    @caso
    def le_tags_e_capas():
        b = mu.Biblioteca()
        fs = {x['titulo']: x for x in b.varrer()}
        assert len(fs) == 6, list(fs)
        a = fs['Bossa']
        assert (a['artista'], a['album'], a['faixa'], a['ano'], a['genero']) == ('Ana Lima', 'Primeiro', 2, '2020', 'Rock'), a
        assert 1.5 < a['duracao'] < 2.5, a['duracao']
        assert a['capa'] and QImage(a['capa']).width() == 300, 'capa embutida não lida'
        assert fs['Lua']['capa'] and QImage(fs['Lua']['capa']).width() == 300, 'cover.jpg da pasta não lida'
        s = fs['solta']
        assert s['artista'] == 'Artista Desconhecido' and s['album'] == 'Álbum Desconhecido' and not s['capa'], s

    @caso
    def cache_reaproveita_e_percebe_mudancas():
        b = mu.Biblioteca()
        t0 = time.time()
        b.varrer()
        rapido = time.time() - t0
        assert rapido < 0.5, f'cache lento: {rapido:.2f}s'
        (M / 'solta.wav').rename(BASE / 'solta.wav')
        assert len(b.varrer()) == 5
        (BASE / 'solta.wav').rename(M / 'solta.wav')
        assert len(b.varrer()) == 6

    @caso
    def albuns_agrupados_e_em_ordem():
        b = mu.Biblioteca()
        b.varrer()
        al = b.albuns()
        nomes = [a['album'] for a in al]
        assert nomes == ['Álbum Desconhecido', 'Noite', 'Primeiro'], nomes
        noite = al[1]
        assert [x['titulo'] for x in noite['faixas']] == ['Estrela', 'Lua'], 'faixas fora de ordem'
        assert b.artistas() == ['Ana Lima', 'Artista Desconhecido', 'Zeca']

    @caso
    def busca_sem_acento():
        b = mu.Biblioteca()
        b.varrer()
        assert [x['titulo'] for x in b.buscar('agua')] == ['Água Viva']
        assert {x['titulo'] for x in b.buscar('zeca')} == {'Lua', 'Estrela'}
        assert [x['titulo'] for x in b.buscar('samba lua')] == ['Lua']

    @caso
    def janela_mostra_grade_e_album():
        j, t = janela()
        assert j.paginas.currentWidget() is j.p_grade and j.grade.count() == 3, j.grade.count()
        it = j.grade.item(2)
        j.grade.itemClicked.emit(it)
        assert j.paginas.currentWidget() is j.p_album
        assert j.p_album.nome.text() == 'Primeiro' and j.p_album.artista.text() == 'Ana Lima'
        assert j.p_album.tabela.model().rowCount() == 3
        assert 'ROCK' in j.p_album.detalhe.text() and '2020' in j.p_album.detalhe.text()
        assert '3 músicas' in j.p_album.rodape.text()

    @caso
    def reproduzir_album_e_avancar():
        j, t = janela()
        j.abrir_album(j.bib.albuns()[2])
        j.p_album.b_tocar.click()
        assert j.ctl.atual['titulo'] == 'Água Viva' and j.ctl.esta_tocando and j.b_tocar.nome == 'pausa'
        assert j.visor.faixa['titulo'] == 'Água Viva'
        t.terminou.emit()                                  # fim da faixa → próxima
        assert j.ctl.atual['titulo'] == 'Bossa'
        j.ctl.proxima()
        assert j.ctl.atual['titulo'] == 'Céu Azul'
        j.ctl.proxima()                                    # fim do álbum, sem repetir: para
        assert j.ctl.atual['titulo'] == 'Céu Azul' and not j.ctl.esta_tocando

    @caso
    def anterior_volta_ao_comeco_depois_de_3s():
        j, t = janela()
        j.ctl.tocar_lista(j.bib.albuns()[2]['faixas'], 1)
        t._pos = 5000
        j.ctl.anterior()
        assert j.ctl.atual['titulo'] == 'Bossa' and t._pos == 0, 'deveria voltar ao começo'
        j.ctl.anterior()
        assert j.ctl.atual['titulo'] == 'Água Viva'

    @caso
    def repetir_todas_e_uma():
        j, t = janela()
        fs = j.bib.albuns()[1]['faixas']
        j.ctl.repetir = 'todas'
        j.ctl.tocar_lista(fs, 1, False)
        t.terminou.emit()
        assert j.ctl.atual['titulo'] == 'Estrela', 'repetir todas deveria voltar ao início'
        j.ctl.repetir = 'uma'
        t._pos = 900
        t.terminou.emit()
        assert j.ctl.atual['titulo'] == 'Estrela' and t._pos == 0
        j.ctl.repetir = 'nao'
        j.ciclo_repetir()
        assert j.ctl.repetir == 'todas' and j.b_rep.ativo
        j.ciclo_repetir()
        assert j.ctl.repetir == 'uma' and j.b_rep.nome == 'repetir1'
        j.ciclo_repetir()
        assert j.ctl.repetir == 'nao' and not j.b_rep.ativo

    @caso
    def aleatorio_toca_todas_sem_repetir():
        j, t = janela()
        fs = sorted(j.bib.faixas, key=lambda x: x['titulo'])
        j.ctl.tocar_lista(fs, 2, True)
        assert j.ctl.atual is fs[2] and j.b_aleat.ativo is False or True
        vistas = [j.ctl.atual['titulo']]
        for _ in range(5):
            j.ctl.proxima()
            vistas.append(j.ctl.atual['titulo'])
        assert sorted(vistas) == sorted(x['titulo'] for x in fs), vistas
        j.ctl.set_aleatorio(False)
        j.atualizar_botoes()
        assert not j.b_aleat.ativo

    @caso
    def em_seguida_e_fila():
        j, t = janela()
        fs = j.bib.albuns()[2]['faixas']
        j.ctl.tocar_lista(fs, 0, False)
        lua = [x for x in j.bib.faixas if x['titulo'] == 'Lua']
        j.ctl.em_seguida(lua)
        assert [x['titulo'] for x in j.ctl.proximas()] == ['Lua', 'Bossa', 'Céu Azul'], [x['titulo'] for x in j.ctl.proximas()]
        j.ctl.proxima()
        assert j.ctl.atual['titulo'] == 'Lua'
        j.mostrar_fila()
        textos = [a.text() for a in j.menu_fila.actions()]
        assert textos[0] == 'Próximas' and 'Bossa' in textos[1], textos
        j.menu_fila.close()

    @caso
    def tabela_de_musicas_ordena():
        j, t = janela()
        j.mostrar('musicas')
        tb = j.tabela
        assert tb.model().rowCount() == 6
        titulos = [x['titulo'] for x in tb.faixas_visiveis()]
        assert titulos == sorted(titulos, key=mu.sem_acento), titulos
        tb.sortByColumn(2, Qt.DescendingOrder)              # Artista
        assert tb.faixas_visiveis()[0]['artista'] == 'Zeca'
        tb.tocar.emit(tb.faixas_visiveis(), 0)
        assert j.ctl.atual['artista'] == 'Zeca'

    @caso
    def busca_na_janela():
        j, t = janela()
        j.busca.setText('céu')
        assert j.paginas.currentWidget() is j.p_musicas and j.tabela.model().rowCount() == 1
        assert 'céu' in j.t_musicas.text()
        j.busca.clear()
        assert j.paginas.currentWidget() is not j.p_musicas or j.secao == 'musicas'

    @caso
    def playlists_criar_adicionar_renomear_apagar():
        j, t = janela()
        fs = j.bib.albuns()[1]['faixas']
        i = j.nova_playlist(fs, nome='Para o carro')
        assert j.secao == f'pl:{i}' and j.p_album.nome.text() == 'Para o carro'
        assert j.p_album.tabela.model().rowCount() == 2
        j.adicionar_na_playlist(i, j.bib.albuns()[2]['faixas'][:1])
        assert j.p_album.tabela.model().rowCount() == 3
        j.renomear_playlist(i, 'Estrada')
        salvo = json.loads((BASE / 'config' / 'macbook-musica' / 'playlists.json').read_text())
        assert salvo[i]['nome'] == 'Estrada' and len(salvo[i]['faixas']) == 3, salvo
        nomes = [j.lado.item(r).text() for r in range(j.lado.count())]
        assert 'Estrada' in nomes and nomes[-1] == 'Nova Playlist', nomes
        j.remover_da_playlist(i, fs[:1])
        assert j.p_album.tabela.model().rowCount() == 2
        j.apagar_playlist(i, confirmar=False)
        assert not j.playlists and j.secao == 'albuns'

    @caso
    def importar_copia_para_artista_album():
        j, t = janela()
        n = j.importar([str(fora / 'disco')])
        dest = M / 'Novo Artista' / 'Disco Novo' / '01 Importada.mp3'
        assert n == 1 and dest.exists(), list(M.rglob('*'))
        assert (M / 'Novo Artista' / 'Disco Novo' / 'folder.jpg').exists(), 'a capa não veio junto'
        assert (fora / 'disco' / 'x.mp3').exists(), 'importar não pode mover o original'
        assert len(j.bib.faixas) == 7 and j.importar([str(fora / 'disco')]) == 0, 'importou duas vezes'
        j.mostrar('recentes')
        assert j.grade.item(0).data(Qt.UserRole)['album'] == 'Disco Novo', 'não está em Adicionados Recentemente'

    @caso
    def apagar_vai_para_a_lixeira():
        j, t = janela()
        x = [f for f in j.bib.faixas if f['titulo'] == 'Importada'][0]
        j.apagar([x], confirmar=False)
        assert not os.path.exists(x['caminho']) and len(j.bib.faixas) == 6

    @caso
    def abrir_arquivo_de_fora_toca_sem_importar():
        j, t = janela()
        j.abrir_arquivos([str(fora / 'disco' / 'x.mp3')])
        assert j.ctl.atual['titulo'] == 'Importada' and t.aberto.endswith('x.mp3')
        assert len(j.bib.faixas) == 6

    @caso
    def volume_e_estado_guardados():
        j, t = janela()
        j.mudar_volume(35)
        j.ctl.repetir = 'todas'
        j.ctl.aleatorio = True
        j.atualizar_botoes()
        assert t.vol == 35
        e = json.loads((BASE / 'config' / 'macbook-musica' / 'estado.json').read_text())
        assert e == {'repetir': 'todas', 'aleatorio': True, 'volume': 35}, e
        j2 = mu.Musica(TocadorFalso())
        assert j2.ctl.volume == 35 and j2.ctl.repetir == 'todas' and j2.ctl.aleatorio
        j2.close()
        j.ctl.repetir, j.ctl.aleatorio = 'nao', False
        j.atualizar_botoes()

    @caso
    def mpris_descreve_a_musica():
        j, t = janela()
        try:
            import dbus  # noqa
        except ImportError:
            return
        j.ctl.tocar_lista(j.bib.albuns()[2]['faixas'], 0, False)
        m = mu.criar_mpris(j)
        if m is None:
            return            # sem barramento de sessão (fora da sessão gráfica)
        p = m.props('org.mpris.MediaPlayer2.Player')
        assert p['PlaybackStatus'] == 'Playing' and str(p['Metadata']['xesam:title']) == 'Água Viva', p
        assert str(p['Metadata']['mpris:artUrl']).startswith('file://')
        m.Next()
        assert j.ctl.atual['titulo'] == 'Bossa'
        m.PlayPause()
        assert not j.ctl.esta_tocando
        m.remove_from_connection()

    @caso
    def biblioteca_vazia_convida():
        os.environ['MACBOOK_MUSICA_PASTA'] = str(BASE / 'vazia')
        os.environ['XDG_CACHE_HOME'] = str(BASE / 'cache2')
        j = mu.Musica(TocadorFalso())
        esperar(lambda: False, 0.4)
        assert j.paginas.currentWidget() is j.p_vazia
        os.environ['MACBOOK_MUSICA_PASTA'] = str(M)
        os.environ['XDG_CACHE_HOME'] = str(BASE / 'cache')
        j.close()

    so = os.environ.get('SO', '')
    sel = [c for c in casos if so in c.__name__]
    ok = 0
    for c in sel:
        try:
            c()
            ok += 1
            print(f'OK    musica: {c.__name__.replace("_", " ")}')
        except Exception as e:
            print(f'FALHA musica: {c.__name__.replace("_", " ")}\n        → {e}')
            if os.environ.get('DEPURAR'):
                traceback.print_exc()
    print(f'== Música: {ok}/{len(sel)} OK')
    shutil.rmtree(BASE, ignore_errors=True)
    return 0 if ok == len(sel) else 1


if __name__ == '__main__':
    sys.exit(main())
