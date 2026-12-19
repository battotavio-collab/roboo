# -*- coding: utf-8 -*-
"""Robô IQ Option Pavios M5 v26 — interface Android (Kivy), sem serviço em segundo plano."""
import os
import json
import threading

try:  # certificados para HTTPS/WebSocket no Android
    import certifi
    os.environ.setdefault("SSL_CERT_FILE", certifi.where())
    os.environ.setdefault("REQUESTS_CA_BUNDLE", certifi.where())
except Exception:
    pass

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.metrics import dp, sp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput
from kivy.utils import get_color_from_hex as hexc

from robo_core import RoboPavisM5Core, API_DISPONIVEL, API_FONTE, API_ERRO

BG = hexc("#12161f")
CARD = hexc("#1b2230")
INPUT_BG = hexc("#0f131a")
AZUL = hexc("#38bdf8")
CINZA = hexc("#94a3b8")
VERDE = hexc("#16a34a")
VERMELHO = hexc("#dc2626")

ATIVOS = ["EURUSD", "GBPUSD", "USDJPY", "AUDCAD", "EURJPY",
          "EURUSD-OTC", "GBPUSD-OTC", "USDJPY-OTC", "AUDCAD-OTC", "EURJPY-OTC"]
MAX_LINHAS_LOG = 300


def _android_keep_awake():
    """Mantém a tela acesa e pede WakeLock (o Android suspende apps em segundo plano)."""
    try:
        from android.runnable import run_on_ui_thread
        from jnius import autoclass

        @run_on_ui_thread
        def _flag():
            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            LP = autoclass("android.view.WindowManager$LayoutParams")
            PythonActivity.mActivity.getWindow().addFlags(LP.FLAG_KEEP_SCREEN_ON)

        _flag()
        PythonActivity = autoclass("org.kivy.android.PythonActivity")
        Context = autoclass("android.content.Context")
        pm = PythonActivity.mActivity.getSystemService(Context.POWER_SERVICE)
        wl = pm.newWakeLock(1, "robopavios:wl")  # 1 = PARTIAL_WAKE_LOCK
        wl.acquire()
        return wl
    except Exception:
        return None


def secao(texto):
    return Label(text=texto, color=AZUL, bold=True, size_hint_y=None, height=dp(30),
                 halign="left", valign="middle", font_size=sp(14),
                 text_size=(Window.width - dp(24), None))


def campo(texto="", senha=False, cor=(1, 1, 1, 1), numerico=False):
    return TextInput(text=texto, password=senha, multiline=False, size_hint_y=None,
                     height=dp(44), background_color=INPUT_BG, foreground_color=cor,
                     cursor_color=(1, 1, 1, 1), padding=(dp(10), dp(12)),
                     input_type="number" if numerico else "text",
                     write_tab=False)


def rotulo(texto):
    return Label(text=texto, color=(0.89, 0.91, 0.94, 1), size_hint_y=None, height=dp(44),
                 halign="left", valign="middle", font_size=sp(13),
                 text_size=(Window.width * 0.4, None))


class RoboApp(App):
    title = "Robô IQ Option Pavios M5 v26"

    def build(self):
        Window.clearcolor = BG
        self.core = RoboPavisM5Core()
        self._ligar_callbacks()
        self._wl = None
        self._linhas_log = []
        self.arq_cfg = os.path.join(self.user_data_dir, "config.json")

        raiz = ScrollView(do_scroll_x=False)
        col = BoxLayout(orientation="vertical", size_hint_y=None, padding=dp(12), spacing=dp(8))
        col.bind(minimum_height=col.setter("height"))
        raiz.add_widget(col)

        # ---- cabeçalho
        col.add_widget(Label(text="🎯 ROBÔ PAVIOS M5", color=AZUL, bold=True, font_size=sp(20),
                             size_hint_y=None, height=dp(36)))
        col.add_widget(Label(text="SUP = PUT  |  INF = CALL  |  Toque M1", color=CINZA,
                             font_size=sp(12), size_hint_y=None, height=dp(20)))
        self.lbl_conn = Label(text="● DESCONECTADO", color=hexc("#ef4444"), bold=True,
                              size_hint_y=None, height=dp(28))
        col.add_widget(self.lbl_conn)

        # ---- 1. conexão
        col.add_widget(secao("1. CONEXÃO E CONTA"))
        g = GridLayout(cols=2, size_hint_y=None, spacing=dp(6), row_default_height=dp(44), row_force_default=True)
        g.bind(minimum_height=g.setter("height"))
        self.ent_email = campo()
        self.ent_email.input_type = "mail"
        self.ent_email.hint_text = "seu e-mail da IQ Option"
        self.ent_senha = campo(senha=True)
        self.ent_senha.hint_text = "sua senha"
        self.spn_conta = Spinner(text="PRACTICE", values=("PRACTICE", "REAL"),
                                 background_color=INPUT_BG, color=(1, 1, 1, 1))
        for t, w in (("E-mail:", self.ent_email), ("Senha:", self.ent_senha), ("Tipo de conta:", self.spn_conta)):
            g.add_widget(rotulo(t))
            g.add_widget(w)
        col.add_widget(g)
        self.btn_conectar = Button(text="CONECTAR CONTA", size_hint_y=None, height=dp(48),
                                   background_normal="", background_color=hexc("#0284c7"), bold=True)
        self.btn_conectar.bind(on_release=self.on_conectar)
        col.add_widget(self.btn_conectar)

        # ---- 2. parâmetros
        col.add_widget(secao("2. PARÂMETROS PAVIOS M5 E GESTÃO"))
        g2 = GridLayout(cols=2, size_hint_y=None, spacing=dp(6), row_default_height=dp(44), row_force_default=True)
        g2.bind(minimum_height=g2.setter("height"))
        self.ent_ativo = campo("EURUSD-OTC")
        self.spn_ativo = Spinner(text="escolher ativo ▼", values=tuple(ATIVOS),
                                 background_color=INPUT_BG, color=CINZA)
        self.spn_ativo.bind(text=self._ativo_escolhido)
        self.ent_qtd_m5 = campo("5", cor=AZUL, numerico=True)
        self.spn_ma = Spinner(text="10", values=("5", "10"), background_color=INPUT_BG, color=(1, 1, 1, 1))
        self.ent_mao1 = campo("2.00", numerico=True)
        self.ent_fator = campo("2.1", cor=hexc("#fbbf24"), numerico=True)
        self.ent_mao3 = campo("8.95", cor=hexc("#f87171"), numerico=True)
        self.ent_sw = campo("20.00", cor=hexc("#4ade80"), numerico=True)
        self.ent_sl = campo("16.00", cor=hexc("#f87171"), numerico=True)
        linhas = [
            ("Ativo (par):", self.ent_ativo), ("", self.spn_ativo),
            ("Candles M5:", self.ent_qtd_m5), ("Média móvel M5:", self.spn_ma),
            ("1ª Mão ($):", self.ent_mao1), ("2ª Mão (fator x):", self.ent_fator),
            ("3ª Mão — última ($):", self.ent_mao3),
            ("Stop Win ($):", self.ent_sw), ("Stop Loss ($):", self.ent_sl),
        ]
        for t, w in linhas:
            g2.add_widget(rotulo(t))
            g2.add_widget(w)
        col.add_widget(g2)

        # ---- 3. placar
        col.add_widget(secao("3. RESULTADOS"))
        self.lbl_saldo = Label(text="Saldo: ---", bold=True, size_hint_y=None, height=dp(26))
        self.lbl_placar = Label(text="Placar: 0W - 0L", bold=True, size_hint_y=None, height=dp(26))
        self.lbl_lucro = Label(text="Lucro: $0.00", color=AZUL, bold=True, font_size=sp(16),
                               size_hint_y=None, height=dp(30))
        self.lbl_mao = Label(text="Próxima Entrada: 1ª Mão", color=hexc("#fbbf24"), bold=True,
                             size_hint_y=None, height=dp(26))
        for w in (self.lbl_saldo, self.lbl_placar, self.lbl_lucro, self.lbl_mao):
            col.add_widget(w)

        # ---- 4. telemetria
        self.lbl_tele_preco = Label(text="M1 Ao Vivo: aguardando início...", color=AZUL, font_size=sp(11),
                                    size_hint_y=None, height=dp(40), halign="left", valign="middle",
                                    text_size=(Window.width - dp(24), None))
        self.lbl_tele_linhas = Label(text="Linhas M5: nenhuma carregada ainda.", color=CINZA, font_size=sp(10),
                                     size_hint_y=None, height=dp(52), halign="left", valign="middle",
                                     text_size=(Window.width - dp(24), None))
        col.add_widget(self.lbl_tele_preco)
        col.add_widget(self.lbl_tele_linhas)

        # ---- botões
        b = BoxLayout(size_hint_y=None, height=dp(54), spacing=dp(8))
        self.btn_iniciar = Button(text="▶ INICIAR", background_normal="", background_color=VERDE, bold=True)
        self.btn_parar = Button(text="⏹ PARAR", background_normal="", background_color=VERMELHO,
                                bold=True, disabled=True)
        self.btn_iniciar.bind(on_release=self.on_iniciar)
        self.btn_parar.bind(on_release=lambda *_: self.core.parar_robo())
        b.add_widget(self.btn_iniciar)
        b.add_widget(self.btn_parar)
        col.add_widget(b)

        # ---- log
        col.add_widget(secao("LOG DE OPERAÇÕES"))
        self.lbl_log = Label(text="", color=hexc("#cbd5e1"), font_size=sp(11), size_hint_y=None,
                             halign="left", valign="top", markup=False)
        self.lbl_log.bind(width=lambda w, v: setattr(w, "text_size", (v, None)))
        self.lbl_log.bind(texture_size=lambda w, ts: setattr(w, "height", max(ts[1], dp(120))))
        col.add_widget(self.lbl_log)

        self._carregar_cfg()
        self.core.log_cb("[APP] versão v26-local iniciada (sem serviço em segundo plano).")
        self.core.log_cb("Sistema pronto. Linhas SUP (pavio superior) -> PUT | Linhas INF (pavio inferior) -> CALL.")
        if API_DISPONIVEL:
            self.core.log_cb(f"[API] Wrapper carregado: {API_FONTE}")
        else:
            self.core.log_cb("[ERRO] iqoptionapi NÃO foi empacotada no APK: " + API_ERRO)
        return raiz

    # ---------- ponte core -> UI (sempre na thread principal) ----------
    def _ui(self, fn):
        Clock.schedule_once(lambda dt: fn(), 0)

    def _ligar_callbacks(self):
        c = self.core
        c.log_cb = lambda m: self._ui(lambda: self._add_log(m))
        c.ui_tele_linhas = lambda t: self._ui(lambda: setattr(self.lbl_tele_linhas, "text", t))
        c.ui_tele_preco = lambda t: self._ui(lambda: setattr(self.lbl_tele_preco, "text", t))
        c.ui_saldo = lambda s: self._ui(lambda: setattr(self.lbl_saldo, "text", f"Saldo: ${float(s):.2f}"))
        c.ui_placar = lambda w, l, lu: self._ui(lambda: self._set_placar(w, l, lu))
        c.ui_mao = lambda t, cor: self._ui(lambda: self._set_mao(t, cor))
        c.ui_conexao = lambda ok, t: self._ui(lambda: self._set_conexao(ok, t))
        c.ui_rodando = lambda r: self._ui(lambda: self._set_rodando(r))
        c.ui_pedir_2fa = self._pedir_2fa_bloqueante

    def _add_log(self, msg):
        self._linhas_log.append(msg)
        if len(self._linhas_log) > MAX_LINHAS_LOG:
            self._linhas_log = self._linhas_log[-MAX_LINHAS_LOG:]
        # mais recente em cima, assim não precisa rolar até o fim
        self.lbl_log.text = "\n".join(reversed(self._linhas_log))

    def _set_placar(self, w, l, lucro):
        self.lbl_placar.text = f"Placar: {w}W - {l}L"
        self.lbl_lucro.text = f"Lucro: ${lucro:.2f}"
        self.lbl_lucro.color = hexc("#22c55e") if lucro >= 0 else hexc("#ef4444")

    def _set_mao(self, txt, cor):
        self.lbl_mao.text = txt
        self.lbl_mao.color = hexc(cor)

    def _set_conexao(self, ok, txt):
        self.lbl_conn.text = txt
        self.lbl_conn.color = hexc("#22c55e") if ok else hexc("#ef4444")
        self.btn_conectar.disabled = False
        self.btn_conectar.text = "RECONECTAR" if ok else "CONECTAR CONTA"

    def _set_rodando(self, r):
        self.btn_iniciar.disabled = r
        self.btn_parar.disabled = not r

    # ---------- ações ----------
    def _ativo_escolhido(self, spinner, texto):
        if texto in ATIVOS:
            self.ent_ativo.text = texto

    def _ler_cfg(self):
        self.core.cfg.update({
            "ativo": self.ent_ativo.text.strip().upper() or "EURUSD-OTC",
            "qtd_m5": self.ent_qtd_m5.text.strip() or "5",
            "ma_m5": self.spn_ma.text,
            "mao1": self.ent_mao1.text.strip(),
            "fator2": self.ent_fator.text.strip(),
            "mao3": self.ent_mao3.text.strip(),
            "stop_win": self.ent_sw.text.strip(),
            "stop_loss": self.ent_sl.text.strip(),
        })

    def on_conectar(self, *_):
        email, senha, conta = self.ent_email.text.strip(), self.ent_senha.text.strip(), self.spn_conta.text
        if not email or not senha:
            self._add_log("Atenção: preencha e-mail e senha!")
            return
        self.btn_conectar.disabled = True
        self.btn_conectar.text = "CONECTANDO..."

        def _run():
            try:
                self.core.conectar(email, senha, conta)  # já atualiza a UI via callbacks
            except Exception as exc:
                self._ui(lambda: self._add_log(f"[ERRO CONEXÃO] {type(exc).__name__}: {exc}"))
                self._ui(lambda: self._set_conexao(False, "● ERRO DE CONEXÃO"))
        threading.Thread(target=_run, daemon=True).start()

        def _vigia(dt):  # nunca deixa o botão preso em CONECTANDO...
            if self.btn_conectar.text == "CONECTANDO...":
                self._add_log("[AVISO] A conexão passou de 75s sem resposta e foi abandonada. "
                              "Confira internet, e-mail e senha e tente de novo.")
                self._set_conexao(False, "● DESCONECTADO")
        Clock.schedule_once(_vigia, 75)

    def _pedir_2fa_bloqueante(self):
        resultado = {"codigo": None}
        evento = threading.Event()

        def abrir(dt):
            box = BoxLayout(orientation="vertical", spacing=dp(8), padding=dp(10))
            box.add_widget(Label(text="Digite o código SMS/Autenticador\nenviado pela IQ Option:"))
            ti = campo(numerico=True)
            box.add_widget(ti)
            btn = Button(text="CONFIRMAR", size_hint_y=None, height=dp(46))
            box.add_widget(btn)
            pop = Popup(title="Código 2FA", content=box, size_hint=(0.9, 0.45), auto_dismiss=False)

            def ok(*_):
                resultado["codigo"] = ti.text.strip() or None
                pop.dismiss()
                evento.set()
            btn.bind(on_release=ok)
            pop.open()
        Clock.schedule_once(abrir, 0)
        evento.wait()
        return resultado["codigo"]

    def on_iniciar(self, *_):
        if not self.core.conectado:
            self._add_log("Aviso: conecte-se à sua conta primeiro!")
            return
        self._ler_cfg()
        self._salvar_cfg()
        if self.spn_conta.text == "REAL":
            box = BoxLayout(orientation="vertical", spacing=dp(8), padding=dp(10))
            box.add_widget(Label(text="Você selecionou a conta REAL.\nDeseja realmente operar com dinheiro real?"))
            linha = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(8))
            nao = Button(text="NÃO")
            sim = Button(text="SIM, OPERAR", background_normal="", background_color=VERMELHO)
            linha.add_widget(nao)
            linha.add_widget(sim)
            box.add_widget(linha)
            pop = Popup(title="Atenção - Conta REAL", content=box, size_hint=(0.9, 0.4), auto_dismiss=False)
            nao.bind(on_release=lambda *_: pop.dismiss())
            sim.bind(on_release=lambda *_: (pop.dismiss(), self._start()))
            pop.open()
        else:
            self._start()

    def _start(self):
        if self._wl is None:
            self._wl = _android_keep_awake()
        self.core.iniciar_robo()

    # ---------- config (nunca grava senha) ----------
    def _salvar_cfg(self):
        try:
            d = dict(self.core.cfg)
            d["email"] = self.ent_email.text.strip()
            d["conta"] = self.spn_conta.text
            with open(self.arq_cfg, "w", encoding="utf-8") as f:
                json.dump(d, f)
        except Exception:
            pass

    def _carregar_cfg(self):
        try:
            with open(self.arq_cfg, encoding="utf-8") as f:
                d = json.load(f)
            self.ent_email.text = d.get("email", "")
            self.spn_conta.text = d.get("conta", "PRACTICE")
            self.ent_ativo.text = d.get("ativo", self.ent_ativo.text)
            self.ent_qtd_m5.text = str(d.get("qtd_m5", "5"))
            self.spn_ma.text = str(d.get("ma_m5", "10"))
            self.ent_mao1.text = str(d.get("mao1", "2.00"))
            self.ent_fator.text = str(d.get("fator2", "2.1"))
            self.ent_mao3.text = str(d.get("mao3", "8.95"))
            self.ent_sw.text = str(d.get("stop_win", "20.00"))
            self.ent_sl.text = str(d.get("stop_loss", "16.00"))
        except Exception:
            pass

    def on_pause(self):
        return True  # permite o app seguir vivo ao ir para segundo plano

    def on_resume(self):
        pass


if __name__ == "__main__":
    RoboApp().run()
