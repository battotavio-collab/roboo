# -*- coding: utf-8 -*-
"""
Núcleo do Robô IQ Option Pavios M5 v24 (sem interface).
A lógica de trading é a MESMA do robo_pavis_m5.py original; só foi removida a
parte do Tkinter. A interface (Kivy) fica em main.py e se conecta pelos
callbacks ui_* abaixo.
"""
import threading
import time
from datetime import datetime

import sys, os
for _p in [os.getcwd(), getattr(sys, "_MEIPASS", ""), os.path.dirname(os.path.abspath(__file__))]:
    if _p and (os.path.isdir(os.path.join(_p, "iqoptionapi")) or os.path.isdir(os.path.join(_p, "fx_iqoption"))) and _p not in sys.path:
        sys.path.insert(0, _p)

API_FONTE = "nenhuma"
API_ERRO = ""
try:
    from fx_iqoption.stable_api import IQ_Option
    API_DISPONIVEL = True
    API_FONTE = "fx-iqoption"
except Exception:
    try:
        from iqoptionapi.stable_api import IQ_Option
        API_DISPONIVEL = True
        API_FONTE = "iqoptionapi"
    except Exception as _e:  # mostra o motivo real no log do app
        API_DISPONIVEL = False
        API_ERRO = f"{type(_e).__name__}: {_e}"


def _diagnostico_ambiente():
    """Versões das bibliotecas de rede (ajuda a achar por que não conecta)."""
    partes = []
    try:
        import sys as _s, ssl as _ssl
        partes.append("py" + _s.version.split()[0])
        partes.append(_ssl.OPENSSL_VERSION)
    except Exception:
        pass
    for _nome in ("requests", "urllib3", "websocket"):
        try:
            _m = __import__(_nome)
            partes.append(f"{_nome} {getattr(_m, '__version__', '?')}")
        except Exception as _e:
            partes.append(f"{_nome} ERRO {type(_e).__name__}")
    return " | ".join(partes)


def _connect_com_timeout(api, codigo=None, timeout=45):
    """api.connect() pode travar para sempre; aqui ele tem limite de tempo."""
    res = {}

    def _w():
        try:
            res["r"] = api.connect(codigo) if codigo else api.connect()
        except Exception as exc:
            import traceback
            res["r"] = (False, f"{type(exc).__name__}: {exc}")
            res["tb"] = traceback.format_exc()

    th = threading.Thread(target=_w, daemon=True)
    th.start()
    th.join(timeout)
    if th.is_alive():
        return False, f"TIMEOUT: sem resposta da IQ Option em {timeout}s", None
    return res["r"][0], res["r"][1], res.get("tb")


class RoboPavisM5Core:
    # --- v23: pavios internos do range (adaptativo) ---
    JANELA_PAVIO = 12        # quantos candles M5 fechados (~1h) são varridos atrás de extremidades de pavio
    PAVIO_FRAC_MIN = 0.15    # pavio precisa ter >= 15% da faixa total do candle para virar nível
    ATUAL_INTERVALO = 10     # a cada N segundos reavalia as extremidades do candle M5 em formação

    # --- v24: regras corrigidas a partir dos exemplos A01/A02 ---
    PERMITIR_PULLBACK = False
    USAR_NIVEIS_ATUAL = False
    ULTIMAS_SEM_FILTRO = 2

    def __init__(self):
        self.api = None
        self.conectado = False
        self.rodando = False
        self.lucro_sessao = 0.0
        self.wins = 0
        self.losses = 0
        self.etapa_gestao = 0  # 0 = Mao 1, 1 = Mao 2 (fator), 2 = Mao 3 (ultima mao)
        self.linhas_ativas = []
        self.bloco_m5_atual = None
        self.cfg = {
            "ativo": "EURUSD-OTC", "qtd_m5": "5", "ma_m5": "10",
            "mao1": "2.00", "fator2": "2.1", "mao3": "8.95",
            "stop_win": "20.00", "stop_loss": "16.00",
        }

        # ---- callbacks de interface (a UI sobrescreve; chamados de threads) ----
        self.log_cb = lambda msg: print(msg)
        self.ui_tele_linhas = lambda txt: None
        self.ui_tele_preco = lambda txt: None
        self.ui_saldo = lambda saldo: None
        self.ui_placar = lambda wins, losses, lucro: None
        self.ui_mao = lambda txt, cor: None
        self.ui_conexao = lambda ok, txt: None
        self.ui_rodando = lambda rodando: None
        self.ui_pedir_2fa = lambda: None      # deve BLOQUEAR e devolver o código (str) ou None

    # ---------------- infraestrutura ----------------
    def log(self, mensagem):
        hora = datetime.now().strftime("%H:%M:%S")
        try:
            self.log_cb(f"[{hora}] {mensagem}")
        except Exception:
            pass

    def conectar(self, email, senha, conta):
        """Bloqueante: chamar em thread."""
        if not API_DISPONIVEL:
            self.log("[ERRO] Biblioteca iqoptionapi não encontrada no app: " + API_ERRO)
            self.ui_conexao(False, "● SEM BIBLIOTECA")
            return False
        if not email or not senha:
            self.log("Preencha e-mail e senha!")
            return False

        self.log(f"Conectando à IQ Option ({conta})...")
        try:
            self.api = IQ_Option(email, senha)
            self.log("[DIAG] " + _diagnostico_ambiente())
            check, reason, _tb = _connect_com_timeout(self.api)
            if _tb:
                self.log("[DIAG] " + _tb.strip().splitlines()[-1])

            if not check and reason == "2FA":
                self.log("Autenticação 2FA solicitada pela IQ Option!")
                codigo_2fa = self.ui_pedir_2fa()
                if codigo_2fa:
                    check, reason, _tb = _connect_com_timeout(self.api, codigo_2fa)

            if check:
                self.api.change_balance(conta)
                self.conectado = True
                saldo = self.api.get_balance()
                self.ui_conexao(True, f"● CONECTADO ({conta})")
                self.ui_saldo(saldo)
                self.log(f"Conectado com sucesso! Saldo atual: ${saldo:.2f}")
                return True
        except Exception as exc:
            reason = f"{type(exc).__name__}: {exc}"

        self.conectado = False
        self.ui_conexao(False, "● ERRO DE CONEXÃO")
        self.log(f"Falha ao conectar: {reason}")
        return False

    def iniciar_robo(self):
        if not self.conectado or not self.api:
            self.log("Conecte-se à sua conta primeiro!")
            return False
        self.rodando = True
        self.etapa_gestao = 0
        self.bloco_m5_atual = None
        self.linhas_ativas = []
        self._atualizar_label_mao()
        self.ui_rodando(True)
        self.log(f"Robô INICIADO | Ativo: {self.cfg['ativo']} | Espera fechamento M5 -> Marca pavis -> 1º Toque M1 (1 ordem por vez)")
        threading.Thread(target=self._loop_operacoes, daemon=True).start()
        return True

    def parar_robo(self):
        self.rodando = False
        self.ui_rodando(False)
        self.log("Solicitação de parada recebida. Encerrando monitoramento...")

    def _valor_mao_atual(self, mao1, fator2, mao3):
        if self.etapa_gestao == 0:
            return round(mao1, 2)
        elif self.etapa_gestao == 1:
            return round(mao1 * fator2, 2)
        else:
            return round(mao3, 2)

    def _atualizar_label_mao(self):
        try:
            mao1 = float(str(self.cfg["mao1"]).replace(",", "."))
            fator2 = float(str(self.cfg["fator2"]).replace(",", "."))
            mao3 = float(str(self.cfg["mao3"]).replace(",", "."))
            val = self._valor_mao_atual(mao1, fator2, mao3)
            nomes = ["1ª Mão (Base)", f"2ª Mão ({fator2}x)", "3ª Mão (Última)"]
            cores = ["#22c55e", "#fbbf24", "#f87171"]
            idx = min(self.etapa_gestao, 2)
            self.ui_mao(f"Próxima: {nomes[idx]} (${val:.2f})", cores[idx])
        except Exception:
            pass

    def _atualizar_placar(self):
        self.ui_placar(self.wins, self.losses, self.lucro_sessao)

    # ================= LÓGICA DOS PAVIOS M5 (S&R) E GATILHO M1 (inalterada) =================
    def _atualizar_linhas_pavis_m5(self, ativo, qtd_candles_m5):
        """
        LEITURA CONTEXTUAL DO MERCADO (roda a cada novo bloco de 5 minutos):

        1) CAIXOTE (range recente): usa SOMENTE candles M5 FECHADOS (o candle M5 atual,
           ainda não formado, nunca entra no cálculo -> a referência é sempre o range anterior).
           Dos últimos N candles (padrão 5) pega apenas as pontas máximas do conjunto:
             - SUP = MAIOR pavio superior entre eles  -> venda (PUT)
             - INF = MAIOR pavio inferior entre eles  -> compra (CALL)
           Candles mesclados/um dentro do outro são ignorados: só vale a extremidade do range máximo.

        2) NÍVEIS ANTIGOS (usados quando o preço rompe o caixote): topos e fundos relevantes
           (pivôs) dos candles M5 mais antigos (30, 45 min ... ~2h). Cada nível guarda se já foi
           ROMPIDO por fechamento de candle M5 depois de formado, para não confundir um suporte
           antigo com resistência (e vice-versa).
        """
        agora_ts = int(time.time())
        inicio_bloco_m5_atual = (agora_ts // 300) * 300
        extra_historico = 24  # ~2h de histórico além do caixote

        velas_m5 = self.api.get_candles(ativo, 300, qtd_candles_m5 + extra_historico + 2, agora_ts)
        if not velas_m5:
            return []

        fechadas = sorted(
            [v for v in velas_m5 if int(v.get("from", 0)) < inicio_bloco_m5_atual],
            key=lambda v: int(v["from"])
        )
        if len(fechadas) < qtd_candles_m5:
            return []

        # ---------- 1) CAIXOTE: extremidades máximas dos últimos N candles M5 fechados ----------
        velas_caixote = fechadas[-qtd_candles_m5:]
        topo = max(float(v["max"]) for v in velas_caixote)
        fundo = min(float(v["min"]) for v in velas_caixote)
        altura = topo - fundo
        if altura <= 0:
            return []

        # candle M5 em formação (ainda não fechado): usado só para saber se um nível já foi rompido ao vivo
        em_formacao = [v for v in velas_m5 if int(v.get("from", 0)) >= inicio_bloco_m5_atual]
        atual_max = max((float(v["max"]) for v in em_formacao), default=None)
        atual_min = min((float(v["min"]) for v in em_formacao), default=None)

        ref_preco = (topo + fundo) / 2.0
        tol = max(altura * 0.03, ref_preco * 0.00001)      # tolerância de toque (escala com o ativo)
        margem = max(altura * 0.10, tol * 3.0)             # distância para considerar rompimento
        dist_min = max(altura * 0.05, tol * 2.0)           # agrupamento de linhas muito próximas

        # Mesclado/lateral: candles consecutivos se sobrepondo e fechamentos sem deriva forte
        sobrepoe = True
        for a, b in zip(velas_caixote[:-1], velas_caixote[1:]):
            if min(float(a["max"]), float(b["max"])) - max(float(a["min"]), float(b["min"])) <= 0:
                sobrepoe = False
                break
        deriva = abs(float(velas_caixote[-1]["close"]) - float(velas_caixote[0]["close"])) / altura
        lateral = sobrepoe and deriva <= 0.60
        regime_m5 = "CAIXOTE_MESCLADO" if lateral else "CAIXOTE_DIRECIONAL"

        hora_ini = datetime.fromtimestamp(int(velas_caixote[0]["from"])).strftime("%H:%M")
        hora_fim = datetime.fromtimestamp(int(velas_caixote[-1]["from"])).strftime("%H:%M")
        toques_topo = sum(1 for v in velas_caixote if float(v["max"]) >= topo - dist_min)
        toques_fundo = sum(1 for v in velas_caixote if float(v["min"]) <= fundo + dist_min)

        linhas = [
            {
                "id": f"CAIXOTE_{hora_ini}-{hora_fim}_SUP", "tipo": "SUP", "origem": "CAIXOTE",
                "desc": f"topo do caixote M5 ({qtd_candles_m5} velas, {toques_topo} toque(s))",
                "preco": topo, "tocada": False, "rompido": False, "lado": None, "regime_m5": regime_m5,
            },
            {
                "id": f"CAIXOTE_{hora_ini}-{hora_fim}_INF", "tipo": "INF", "origem": "CAIXOTE",
                "desc": f"fundo do caixote M5 ({qtd_candles_m5} velas, {toques_fundo} toque(s))",
                "preco": fundo, "tocada": False, "rompido": False, "lado": None, "regime_m5": regime_m5,
            },
        ]

        # ---------- 1b) PAVIOS INTERNOS DO RANGE (v23) ----------
        # Cada candle M5 fechado recente (~1h) que tenha pavio relevante gera um nível na ponta do pavio:
        #   ponta do pavio SUPERIOR (resistência) -> PUT  |  ponta do pavio INFERIOR (suporte) -> CALL
        # Valem tanto dentro do caixote quanto fora. O papel (suporte/resistência) vira de lado automaticamente
        # se o nível já foi rompido (pullback), igual aos demais níveis.
        pavios_novos = []
        velas_pavio = fechadas[-max(self.JANELA_PAVIO, qtd_candles_m5):]
        for idx_v in range(len(velas_pavio) - 1, -1, -1):  # do mais recente para o mais antigo
            vela = velas_pavio[idx_v]
            posteriores = velas_pavio[idx_v + 1:]
            hi, lo = float(vela["max"]), float(vela["min"])
            op, cl = float(vela["open"]), float(vela["close"])
            faixa = hi - lo
            if faixa <= 0:
                continue
            pav_sup = hi - max(op, cl)
            pav_inf = min(op, cl) - lo
            hora_v = datetime.fromtimestamp(int(vela["from"])).strftime("%H:%M")
            idade_min = int((inicio_bloco_m5_atual - int(vela["from"])) / 60)
            lim_pav = max(tol, faixa * self.PAVIO_FRAC_MIN)
            if idx_v >= len(velas_pavio) - self.ULTIMAS_SEM_FILTRO:
                lim_pav = 0.0  # range anterior imediato: a ponta (máxima/mínima) já é a extremidade

            if pav_sup >= lim_pav and (fundo - margem) <= hi <= (topo + margem):
                if not any(l["tipo"] == "SUP" and abs(l["preco"] - hi) < dist_min for l in linhas):
                    rompido = any(float(v["close"]) > hi + tol for v in posteriores) or \
                              (atual_max is not None and atual_max > hi + margem)
                    linhas.append({
                        "id": f"PAVIO_{hora_v}_SUP", "tipo": "SUP", "origem": "PAVIO",
                        "desc": f"ponta do pavio superior {hora_v} ({idade_min}min atrás)",
                        "preco": hi, "tocada": False, "rompido": rompido, "lado": None, "regime_m5": regime_m5,
                    })
                    pavios_novos.append(f"{hi:.5f}{'*' if rompido else ''}(S)")

            if pav_inf >= lim_pav and (fundo - margem) <= lo <= (topo + margem):
                if not any(l["tipo"] == "INF" and abs(l["preco"] - lo) < dist_min for l in linhas):
                    rompido = any(float(v["close"]) < lo - tol for v in posteriores) or \
                              (atual_min is not None and atual_min < lo - margem)
                    linhas.append({
                        "id": f"PAVIO_{hora_v}_INF", "tipo": "INF", "origem": "PAVIO",
                        "desc": f"ponta do pavio inferior {hora_v} ({idade_min}min atrás)",
                        "preco": lo, "tocada": False, "rompido": rompido, "lado": None, "regime_m5": regime_m5,
                    })
                    pavios_novos.append(f"{lo:.5f}{'*' if rompido else ''}(I)")

        # ---------- 2) NÍVEIS ANTIGOS: pivôs (topos/fundos) anteriores ao caixote ----------
        k = 2  # pivô = vela cuja máxima/mínima é a maior/menor entre 2 vizinhas de cada lado
        inicio_caixote = len(fechadas) - qtd_candles_m5
        ultimo_i = min(inicio_caixote, len(fechadas) - k) - 1
        for i in range(ultimo_i, k - 1, -1):  # do mais recente para o mais antigo
            vizinhas = [fechadas[j] for j in range(i - k, i + k + 1) if j != i]
            vela = fechadas[i]
            idade_min = int((inicio_bloco_m5_atual - int(vela["from"])) / 60)
            hora_v = datetime.fromtimestamp(int(vela["from"])).strftime("%H:%M")
            posteriores = fechadas[i + 1:]

            alta = float(vela["max"])
            if all(alta >= float(v["max"]) for v in vizinhas):
                if not any(l["tipo"] == "SUP" and abs(l["preco"] - alta) < dist_min for l in linhas):
                    rompido = any(float(v["close"]) > alta + tol for v in posteriores)
                    toques = sum(1 for v in fechadas if abs(float(v["max"]) - alta) <= dist_min)
                    linhas.append({
                        "id": f"M5_{hora_v}_TOPO", "tipo": "SUP", "origem": "ANTIGO",
                        "desc": f"topo antigo {hora_v} ({idade_min}min atrás, {toques} toque(s))",
                        "preco": alta, "tocada": False, "rompido": rompido, "lado": None, "regime_m5": regime_m5,
                    })

            baixa = float(vela["min"])
            if all(baixa <= float(v["min"]) for v in vizinhas):
                if not any(l["tipo"] == "INF" and abs(l["preco"] - baixa) < dist_min for l in linhas):
                    rompido = any(float(v["close"]) < baixa - tol for v in posteriores)
                    toques = sum(1 for v in fechadas if abs(float(v["min"]) - baixa) <= dist_min)
                    linhas.append({
                        "id": f"M5_{hora_v}_FUNDO", "tipo": "INF", "origem": "ANTIGO",
                        "desc": f"fundo antigo {hora_v} ({idade_min}min atrás, {toques} toque(s))",
                        "preco": baixa, "tocada": False, "rompido": rompido, "lado": None, "regime_m5": regime_m5,
                    })

        # ---------- estado compartilhado com o gatilho M1 ----------
        self.caixote = {"topo": topo, "fundo": fundo, "altura": altura, "tol": tol, "margem": margem,
                        "lateral": lateral, "dist_min": dist_min}
        self.regime_m5_atual = regime_m5
        self.faixa_m5_anterior = (fundo, topo)
        # extremos já vistos neste bloco M5 (se o robô iniciou no meio do bloco, parte do candle em formação)
        self._ext_min = atual_min
        self._ext_max = atual_max

        ultimo_close = float(fechadas[-1]["close"])
        antigos = [l for l in linhas if l["origem"] == "ANTIGO"]
        acima = sorted([l["preco"] for l in antigos if l["preco"] > ultimo_close])[:3]
        abaixo = sorted([l["preco"] for l in antigos if l["preco"] <= ultimo_close], reverse=True)[:3]
        resumo_acima = ", ".join(f"{p:.5f}" for p in acima) or "-"
        resumo_abaixo = ", ".join(f"{p:.5f}" for p in abaixo) or "-"

        txt_linhas = (
            f"[{regime_m5}] Caixote: {fundo:.5f}..{topo:.5f} | "
            f"Pavios internos: {len(pavios_novos)} | Antigos acima: [{resumo_acima}] | abaixo: [{resumo_abaixo}]"
        )
        self.ui_tele_linhas(txt_linhas)

        self.log(
            f"[CAIXOTE M5] {'MESCLADO/LATERAL' if lateral else 'DIRECIONAL'} | "
            f"CALL no fundo {fundo:.5f} | PUT no topo {topo:.5f} | {len(antigos)} nível(is) antigo(s) em memória (rompimento)"
        )
        if pavios_novos:
            self.log(f"[PAVIOS INTERNOS M5] {len(pavios_novos)} ponta(s) monitorada(s): {', '.join(pavios_novos)}  (* = já rompido -> pullback; S=PUT/I=CALL se não rompido)")
        return linhas

    def _atualizar_niveis_candle_atual(self, ativo, preco_atual):
        """
        v23 — RANGE ADAPTATIVO: acompanha o candle M5 que está se formando agora.
        Quando o preço se afasta da máxima (ou mínima) do candle em formação, forma-se um pavio ali:
        a máxima vira resistência (PUT no reteste) e a mínima vira suporte (CALL no reteste).
        Roda a cada ATUAL_INTERVALO segundos, preservando o estado (tocada/lado/cooldown) dos níveis.
        """
        cx = getattr(self, "caixote", None)
        if not cx or not self.linhas_ativas:
            return
        try:
            agora_ts = int(time.time())
            inicio = (agora_ts // 300) * 300
            velas = self.api.get_candles(ativo, 300, 2, agora_ts)
            atual = [v for v in (velas or []) if int(v.get("from", 0)) >= inicio]
            if not atual:
                return
            cur_max = max(float(v["max"]) for v in atual)
            cur_min = min(float(v["min"]) for v in atual)
        except Exception:
            return

        tol, margem, dist_min = cx["tol"], cx["margem"], cx.get("dist_min", cx["tol"] * 2.0)
        banda = tol * 2.5
        afastou = banda * 2.0  # distância mínima do extremo para considerar que já "fez pavio"

        def _upsert(id_nivel, tipo, preco, desc):
            existente = next((l for l in self.linhas_ativas if l["id"] == id_nivel), None)
            if existente:
                if abs(existente["preco"] - preco) <= dist_min:
                    existente["preco"] = preco          # extremo só se estendeu um pouco: mantém estado
                    return
                self.linhas_ativas.remove(existente)    # extremo mudou de verdade: é um nível novo
            # não duplicar nível que já existe na mesma região (caixote / pavio fechado / antigo)
            if any(l["tipo"] == tipo and l["id"] != id_nivel and abs(l["preco"] - preco) < dist_min for l in self.linhas_ativas):
                return
            self.linhas_ativas.append({
                "id": id_nivel, "tipo": tipo, "origem": "ATUAL", "desc": desc, "preco": preco,
                "tocada": False, "rompido": False, "lado": None,
                "regime_m5": getattr(self, "regime_m5_atual", None),
            })
            self.log(f"[RANGE ATUAL] Novo nível monitorado: {desc} @ {preco:.5f}")

        if preco_atual <= cur_max - afastou:
            _upsert("ATUAL_SUP", "SUP", cur_max, "máxima do candle M5 atual (pavio superior em formação)")
        else:
            self.linhas_ativas = [l for l in self.linhas_ativas if l["id"] != "ATUAL_SUP" or l.get("tocada")]
        if preco_atual >= cur_min + afastou:
            _upsert("ATUAL_INF", "INF", cur_min, "mínima do candle M5 atual (pavio inferior em formação)")
        else:
            self.linhas_ativas = [l for l in self.linhas_ativas if l["id"] != "ATUAL_INF" or l.get("tocada")]

    def _calcular_media_m5(self, ativo, periodo=10):
        """
        Calcula a média móvel (SMA/EMA) no time frame de 5 minutos (velas fechadas)
        para contextualizar se o mercado está abaixo da média (viés de queda / pullback de venda)
        ou acima da média (viés de alta / pullback de compra).
        """
        try:
            periodo = max(2, int(periodo))
            agora_ts = int(time.time())
            inicio_bloco_m5_atual = (agora_ts // 300) * 300
            velas = self.api.get_candles(ativo, 300, periodo + 5, agora_ts)
            if not velas:
                return None
            fechadas = [v for v in velas if int(v.get("from", 0)) < inicio_bloco_m5_atual]
            if len(fechadas) < periodo:
                return None
            closes = [float(v["close"]) for v in fechadas[-periodo:]]
            sma = sum(closes) / len(closes)
            # EMA leve para dar peso maior aos candles M5 mais recentes
            mult = 2.0 / (periodo + 1.0)
            ema = closes[0]
            for c in closes[1:]:
                ema = (c - ema) * mult + ema
            return round((sma + ema) / 2.0, 6)
        except Exception:
            return None

    def _verificar_primeiro_toque_m1(self, preco_atual, preco_anterior=None, tolerancia=None, max_pavio_m1=None, min_pavio_m1=None, media_m5=None):
        """
        GATILHO M1 — primeiro toque em uma linha (1 entrada por linha, por bloco M5).

        Onde operar (depende de onde o preço está agora):
          - DENTRO do caixote M5  -> só as extremidades do range máximo:
                toque no TOPO (vindo de baixo) = PUT | toque no FUNDO (vindo de cima) = CALL
          - FORA do caixote (rompeu) -> passa a usar também os topos/fundos antigos (30/45min+)
                e as bordas do caixote já rompidas.

        Para NÃO confundir suporte com resistência, o papel do nível depende do lado de onde o preço vem:
          v24 — papel FIXO pelo tipo de pavio (exemplos A01/A02):
          - ponta de pavio SUPERIOR de range anterior (resistência) tocada vindo de BAIXO -> PUT
          - ponta de pavio INFERIOR de range anterior (suporte) tocada vindo de CIMA     -> CALL
          Sem pullback (PERMITIR_PULLBACK=False): se o preço já passou do nível e voltou, ou veio pelo lado
          oposto, NÃO entra (e registra [IGNORADO] no log). O candle M5 atual é só referência do range atual.
        """
        cx = getattr(self, "caixote", None)
        if preco_anterior is None or not cx:
            return None, None, None

        tol = cx["tol"]
        margem = cx["margem"]
        banda = tol * 2.5
        topo_m1 = max(preco_atual, max_pavio_m1 if max_pavio_m1 is not None else preco_atual)
        fundo_m1 = min(preco_atual, min_pavio_m1 if min_pavio_m1 is not None else preco_atual)
        agora_ts = time.time()

        # extremos de preço vistos neste bloco (para saber se o nível já foi rompido ao vivo)
        ext_max = getattr(self, "_ext_max", None)
        ext_min = getattr(self, "_ext_min", None)
        ext_max = preco_atual if ext_max is None else max(ext_max, preco_atual)
        ext_min = preco_atual if ext_min is None else min(ext_min, preco_atual)
        self._ext_max, self._ext_min = ext_max, ext_min

        dentro_caixote = (cx["fundo"] - margem) <= preco_atual <= (cx["topo"] + margem)

        # v23: pontas de pavio (PAVIO/ATUAL) usam faixa de toque mais justa: só entra quando realmente encosta.
        # Caixote e níveis antigos mantêm a faixa original.
        def _banda_ln(ln):
            return tol * 1.2 if ln.get("origem") in ("PAVIO", "ATUAL") else banda

        # Lado de origem de cada linha: de onde o preço vinha antes de entrar na faixa de toque
        for ln in self.linhas_ativas:
            dist = preco_atual - ln["preco"]
            b_ln = _banda_ln(ln)
            if dist > b_ln:
                ln["lado"] = "cima"
            elif dist < -b_ln:
                ln["lado"] = "baixo"

        candidatos = []
        for ln in self.linhas_ativas:
            if ln.get("tocada"):
                continue
            if agora_ts < ln.get("cooldown_ate", 0):
                continue
            if dentro_caixote and ln.get("origem") not in ("CAIXOTE", "PAVIO", "ATUAL"):
                continue  # dentro do range opera as pontas do caixote + pontas de pavio dos candles recentes

            nivel = ln["preco"]
            dist = preco_atual - nivel
            if abs(dist) > _banda_ln(ln):
                continue

            lado = ln.get("lado")
            if lado is None:  # robô iniciou já encostado na linha
                if preco_anterior < nivel:
                    lado = "baixo"
                elif preco_anterior > nivel:
                    lado = "cima"
                else:
                    continue

            if lado == "baixo" and topo_m1 < nivel - tol * 2.0:
                continue
            if lado == "cima" and fundo_m1 > nivel + tol * 2.0:
                continue

            tipo = ln["tipo"]
            if tipo == "SUP":
                rompido = ln.get("rompido", False) or ext_max > nivel + margem
            else:
                rompido = ln.get("rompido", False) or ext_min < nivel - margem

            direcao, texto = None, None
            if lado == "baixo":
                if tipo == "SUP" and not rompido:
                    direcao, texto = "put", f"🔴 RESISTÊNCIA — {ln['desc']} -> PUT"
                elif tipo == "INF" and rompido and self.PERMITIR_PULLBACK:
                    direcao, texto = "put", f"🔴 PULLBACK — ex-suporte virou resistência ({ln['desc']}) -> PUT"
            else:  # lado == "cima"
                if tipo == "INF" and not rompido:
                    direcao, texto = "call", f"🟢 SUPORTE — {ln['desc']} -> CALL"
                elif tipo == "SUP" and rompido and self.PERMITIR_PULLBACK:
                    direcao, texto = "call", f"🟢 PULLBACK — ex-resistência virou suporte ({ln['desc']}) -> CALL"

            if direcao:
                candidatos.append((abs(dist), direcao, ln, texto))
            elif not ln.get("ign_log"):
                ln["ign_log"] = True
                if tipo == "SUP":
                    motivo = "extremidade de pavio SUPERIOR já ultrapassada/revisitada por cima: resistência nunca vira CALL"
                else:
                    motivo = "extremidade de pavio INFERIOR já perdida/revisitada por baixo: suporte nunca vira PUT"
                self.log(f"[IGNORADO] Toque em {ln['desc']} @ {nivel:.5f} sem entrada — {motivo}.")

        if not candidatos:
            return None, None, None

        candidatos.sort(key=lambda c: c[0])
        _, direcao, ln, texto = candidatos[0]
        ln["tocada"] = True
        return direcao, ln, texto

    def _verificar_disponibilidade_ativo(self, ativo):
        """
        Consulta get_all_open_time() com segurança contra None para verificar se o ativo
        está aberto em Turbo/Binária/Digital. Se retornar None, não gera aviso falso
        e deixa a execução tentar os métodos disponíveis com log detalhado.
        """
        try:
            if not hasattr(self.api, "get_all_open_time"):
                return
            abertos = self.api.get_all_open_time()
            if not isinstance(abertos, dict) or not abertos:
                return

            turbo_map = abertos.get("turbo") or {}
            binary_map = abertos.get("binary") or {}
            digital_map = abertos.get("digital") or {}

            turbo_ok = bool((turbo_map.get(ativo) or {}).get("open", False))
            binary_ok = bool((binary_map.get(ativo) or {}).get("open", False))
            digital_ok = bool((digital_map.get(ativo) or {}).get("open", False))

            self.log(
                f"[DISPONIBILIDADE {ativo}] Turbo(1-5m): {'ABERTO' if turbo_ok else 'FECHADO'} | "
                f"Binária: {'ABERTO' if binary_ok else 'FECHADO'} | "
                f"Digital: {'ABERTO' if digital_ok else 'FECHADO'}"
            )

            if not (turbo_ok or binary_ok or digital_ok):
                alternativas = []
                for mod_nome, mapa in (("turbo", turbo_map), ("digital", digital_map), ("binary", binary_map)):
                    if not isinstance(mapa, dict):
                        continue
                    for par, info in mapa.items():
                        if isinstance(info, dict) and info.get("open") and par not in alternativas:
                            alternativas.append(f"{par}({mod_nome})")
                        if len(alternativas) >= 8:
                            break
                    if len(alternativas) >= 8:
                        break
                if alternativas:
                    self.log(f"[ATIVOS ABERTOS AGORA] Sugestões disponíveis: {', '.join(alternativas)}")
        except Exception:
            pass

    def _diagnosticar_instrumentos_ativos(self, ativo):
        """
        Tenta identificar quais instrumentos / ativos respondem na corretora quando
        a compra binária é recusada e a digital dá timeout.
        """
        try:
            if hasattr(self.api, "get_all_open_time"):
                ab = self.api.get_all_open_time()
                if isinstance(ab, dict):
                    abertos_agora = []
                    for mod in ("turbo", "binary", "digital"):
                        mapa = ab.get(mod)
                        if isinstance(mapa, dict):
                            for par, info in mapa.items():
                                if isinstance(info, dict) and info.get("open"):
                                    abertos_agora.append(f"{par}[{mod}]")
                    if abertos_agora:
                        self.log(f"[DIAGNÓSTICO API] Abertos reportados: {', '.join(abertos_agora[:8])}")
                    else:
                        self.log("[DIAGNÓSTICO API] get_all_open_time() não listou pares abertos neste instante.")
        except Exception:
            pass

    # ================= LEITURA DE RESULTADO (get_optioninfo_v2) =================
    def _ler_resultado_imediato_api(self, id_ordem):
        if hasattr(self.api, "get_optioninfo_v2"):
            try:
                res = self.api.get_optioninfo_v2(10)
                msg = res.get("msg", {}) if isinstance(res, dict) else {}
                closed = msg.get("closed_options", [])
                if isinstance(closed, list):
                    alvo = int(id_ordem) if str(id_ordem).isdigit() else id_ordem
                    for item in closed:
                        ids = item.get("id", [])
                        if not isinstance(ids, list):
                            ids = [ids]
                        if alvo in ids or str(id_ordem) in [str(x) for x in ids]:
                            win_flag = str(item.get("win", "")).lower()
                            investido = float(item.get("amount", 0) or 0)
                            retorno = float(item.get("win_amount", 0) or 0)
                            if win_flag == "win":
                                return round(retorno - investido, 2)
                            elif win_flag in ("loose", "loss"):
                                return round(-investido, 2)
                            elif win_flag == "equal":
                                return 0.0
            except Exception as e:
                self.log(f"[DEBUG optioninfo_v2] {e}")

        for fn_name in ("check_win_v3", "check_win_v2"):
            if hasattr(self.api, fn_name):
                try:
                    ret = getattr(self.api, fn_name)(id_ordem)
                    if isinstance(ret, (tuple, list)) and len(ret) >= 2:
                        status_w, lucro_w = ret[0], ret[1]
                        if lucro_w is not None:
                            return float(lucro_w)
                        if str(status_w).lower() in ("win", "loose", "loss", "equal"):
                            return 0.0
                except Exception:
                    pass

        return None

    def _aguardar_resultado_binaria(self, id_ordem, expiracao_min, saldo_inicial_ciclo=None):
        inicio = time.time()
        duracao_seg = max(int(expiracao_min), 1) * 60
        prazo_minimo = inicio + duracao_seg
        prazo_maximo = inicio + duracao_seg + 45

        while time.time() < prazo_maximo:
            if time.time() >= prazo_minimo:
                lucro = self._ler_resultado_imediato_api(id_ordem)
                if lucro is not None:
                    self.log(f"[RESULTADO] Ordem {id_ordem} encerrada -> lucro={lucro:+.2f}")
                    return lucro

                if saldo_inicial_ciclo is not None and time.time() >= inicio + duracao_seg + 5:
                    try:
                        saldo_agora = float(self.api.get_balance())
                        diff_saldo = round(saldo_agora - float(saldo_inicial_ciclo), 2)
                        if abs(diff_saldo) > 0.001:
                            self.log(f"[RESULTADO SALDO] Variação detectada: {diff_saldo:+.2f}")
                            return diff_saldo
                    except Exception:
                        pass

            time.sleep(1.5)

        if saldo_inicial_ciclo is not None:
            try:
                saldo_agora = float(self.api.get_balance())
                diff_saldo = round(saldo_agora - float(saldo_inicial_ciclo), 2)
                if abs(diff_saldo) > 0.001:
                    return diff_saldo
            except Exception:
                pass

        self.log(f"[AVISO] Sem confirmação imediata da ordem {id_ordem}; liberando ciclo.")
        return 0.0

    def _aguardar_resultado_digital(self, id_ordem, expiracao_min, saldo_inicial_ciclo=None):
        inicio = time.time()
        duracao_seg = max(int(expiracao_min), 1) * 60
        prazo_minimo = inicio + duracao_seg
        prazo_maximo = inicio + duracao_seg + 45

        while time.time() < prazo_maximo:
            if time.time() >= prazo_minimo:
                if hasattr(self.api, "check_win_digital_v2"):
                    try:
                        done, lucro_dig = self.api.check_win_digital_v2(id_ordem)
                        if done and lucro_dig is not None:
                            lucro_val = round(float(lucro_dig), 2)
                            self.log(f"[RESULTADO DIGITAL] Ordem {id_ordem} encerrada -> lucro={lucro_val:+.2f}")
                            return lucro_val
                    except Exception:
                        pass

                if saldo_inicial_ciclo is not None and time.time() >= inicio + duracao_seg + 5:
                    try:
                        saldo_agora = float(self.api.get_balance())
                        diff_saldo = round(saldo_agora - float(saldo_inicial_ciclo), 2)
                        if abs(diff_saldo) > 0.001:
                            self.log(f"[RESULTADO SALDO DIGITAL] Variação detectada: {diff_saldo:+.2f}")
                            return diff_saldo
                    except Exception:
                        pass

            time.sleep(1.5)

        if saldo_inicial_ciclo is not None:
            try:
                saldo_agora = float(self.api.get_balance())
                diff_saldo = round(saldo_agora - float(saldo_inicial_ciclo), 2)
                if abs(diff_saldo) > 0.001:
                    return diff_saldo
            except Exception:
                pass

        self.log(f"[AVISO] Sem confirmação imediata da ordem digital {id_ordem}; liberando ciclo.")
        return 0.0

    def _chamar_digital_com_timeout(self, ativo, valor, direcao, exp_dig, timeout_seg=6.0):
        """
        Executa buy_digital_spot / buy_digital_spot_v2 em thread isolada com timeout
        rigoroso, pois a biblioteca iqoptionapi pode travar aguardando resposta do
        WebSocket em alguns ativos/horários.
        """
        resultado = {"status": False, "id": None, "erro": None}

        def _worker():
            try:
                if hasattr(self.api, "subscribe_strike_list"):
                    try:
                        self.api.subscribe_strike_list(ativo, exp_dig)
                        time.sleep(0.5)
                    except Exception:
                        pass

                st, oid = False, None
                if hasattr(self.api, "buy_digital_spot_v2"):
                    try:
                        st, oid = self.api.buy_digital_spot_v2(ativo, valor, direcao, exp_dig)
                    except Exception as e2:
                        resultado["erro"] = f"v2: {e2}"

                if (not st or not oid) and hasattr(self.api, "buy_digital_spot"):
                    try:
                        st, oid = self.api.buy_digital_spot(ativo, valor, direcao, exp_dig)
                    except Exception as e1:
                        resultado["erro"] = f"v1: {e1}"

                resultado["status"] = bool(st)
                resultado["id"] = oid
            except Exception as exc:
                resultado["erro"] = str(exc)

        th = threading.Thread(target=_worker, daemon=True)
        th.start()
        th.join(timeout=timeout_seg)

        if th.is_alive():
            self.log(f"[TIMEOUT DIGITAL] Sem resposta da IQ Option em {timeout_seg:.0f}s para {ativo} ({exp_dig}m).")
            return False, None

        if resultado["erro"] and not resultado["status"]:
            self.log(f"[INFO DIGITAL] {resultado['erro']}")

        return resultado["status"], resultado["id"]

    def _executar_ordem_proxima_vela(self, ativo, valor, direcao, expiracao_min):
        saldo_antes = None
        try:
            saldo_antes = float(self.api.get_balance())
        except Exception:
            saldo_antes = None

        self.log(f"[EXEC] Enviando BINÁRIA -> ativo={ativo} | dir={direcao.upper()} | val=${valor:.2f} | exp={expiracao_min}m (próxima vela)")
        try:
            status, id_ordem = self.api.buy(valor, ativo, direcao, expiracao_min)
            self.log(f"[RET API] status={repr(status)} | id_ordem={repr(id_ordem)}")
            motivo = str(id_ordem or "").lower()
            indisponivel_binaria = (not status) and (
                "not available" in motivo or "suspended" in motivo or "cannot purchase" in motivo
            )

            if indisponivel_binaria:
                exp_dig = 1 if expiracao_min <= 1 else 5
                self.log(f"[FALLBACK DIGITAL] Binária indisponível para {ativo}. Tentando DIGITAL ({exp_dig}m)...")
                dig_status, dig_id = self._chamar_digital_com_timeout(ativo, valor, direcao, exp_dig, timeout_seg=6.0)
                self.log(f"[RET DIGITAL] status={repr(dig_status)} | id_ordem={repr(dig_id)}")
                if dig_status and dig_id:
                    self.log(f"[EXEC] Ordem DIGITAL aberta (ID {dig_id}). Aguardando fechamento...")
                    return self._aguardar_resultado_digital(dig_id, exp_dig, saldo_antes)
                self._diagnosticar_instrumentos_ativos(ativo)
                self.log(f"[BLOQUEIO CORRETORA] {ativo} sem compra disponível na corretora neste momento.")
                return None

            if not status or not id_ordem:
                return None
            self.log(f"[EXEC] Ordem aberta (ID {id_ordem}). Aguardando fechamento da próxima vela M1...")
            return self._aguardar_resultado_binaria(id_ordem, expiracao_min, saldo_antes)
        except Exception as exc:
            self.log(f"[EXCEPTION] {type(exc).__name__}: {exc}")
            return None

    # ================= LOOP PRINCIPAL =================
    def _loop_operacoes(self):
        ativo = str(self.cfg["ativo"]).strip().upper()
        try:
            qtd_m5 = max(1, int(self.cfg["qtd_m5"]))
            mao1 = float(str(self.cfg["mao1"]).replace(",", "."))
            fator2 = float(str(self.cfg["fator2"]).replace(",", "."))
            mao3 = float(str(self.cfg["mao3"]).replace(",", "."))
            stop_win = float(str(self.cfg["stop_win"]).replace(",", "."))
            stop_loss = float(str(self.cfg["stop_loss"]).replace(",", "."))
        except (ValueError, KeyError):
            self.log("[ERRO] Verifique os valores numéricos informados nos campos!")
            self.parar_robo()
            return

        self._verificar_disponibilidade_ativo(ativo)

        stream_ativo = False
        try:
            self.api.start_candles_stream(ativo, 60, 1)
            stream_ativo = True
        except Exception:
            stream_ativo = False

        ultimo_minuto_operado = None
        preco_anterior = None
        media_m5 = None
        ultimo_check_ma = 0
        ultimo_check_atual = 0
        try:
            periodo_ma = int(self.cfg["ma_m5"])
        except Exception:
            periodo_ma = 10

        while self.rodando:
            if self.lucro_sessao >= stop_win:
                self.log(f"🎯 STOP WIN ATINGIDO! Lucro total: ${self.lucro_sessao:.2f}")
                self.parar_robo()
                break

            if self.lucro_sessao <= -stop_loss:
                self.log(f"🛑 STOP LOSS ATINGIDO! Prejuízo: ${self.lucro_sessao:.2f}")
                self.parar_robo()
                break

            agora_ts = int(time.time())
            bloco_m5 = agora_ts // 300  # Muda exatamente a cada 5 minutos subsequentes
            chave_minuto_m1 = datetime.now().strftime("%Y-%m-%d %H:%M")
            seg_atual = int(datetime.now().strftime("%S"))

            # Obtém preço atual e extremidades em tempo real no M1
            preco_atual = None
            max_pavio_m1 = None
            min_pavio_m1 = None
            try:
                if stream_ativo and hasattr(self.api, "get_realtime_candles"):
                    rt = self.api.get_realtime_candles(ativo, 60)
                    if isinstance(rt, dict) and len(rt) > 0:
                        k_ult = sorted(rt.keys())[-1]
                        c_rt = rt[k_ult]
                        preco_atual = float(c_rt.get("close"))
                        if c_rt.get("max") is not None:
                            max_pavio_m1 = float(c_rt.get("max"))
                        if c_rt.get("min") is not None:
                            min_pavio_m1 = float(c_rt.get("min"))
                if preco_atual is None:
                    v_m1 = self.api.get_candles(ativo, 60, 1, time.time())
                    if v_m1:
                        preco_atual = float(v_m1[-1]["close"])
                        max_pavio_m1 = float(v_m1[-1].get("max", preco_atual))
                        min_pavio_m1 = float(v_m1[-1].get("min", preco_atual))
            except Exception as e:
                self.log(f"[AVISO PREÇO M1] {e}")
                time.sleep(1)
                continue

            if preco_atual is None:
                time.sleep(0.5)
                continue

            # Atualiza média M5 a cada 15s para filtro de Pullback / Resistência
            if (agora_ts - ultimo_check_ma) >= 15:
                ultimo_check_ma = agora_ts
                ma_nova = self._calcular_media_m5(ativo, periodo_ma)
                if ma_nova is not None:
                    media_m5 = ma_nova

            # A cada novo ciclo de 5 minutos subsequentes, atualiza os pavis superiores e inferiores dos 5 candles M5 anteriores
            if bloco_m5 != self.bloco_m5_atual:
                try:
                    novas = self._atualizar_linhas_pavis_m5(ativo, qtd_m5)
                    if novas:
                        self.linhas_ativas = novas
                        self.bloco_m5_atual = bloco_m5
                        ultimo_check_atual = 0
                        ma_ciclo = self._calcular_media_m5(ativo, periodo_ma)
                        if ma_ciclo is not None:
                            media_m5 = ma_ciclo
                        if media_m5 is not None:
                            self.log(f"[MÉDIA M5 ({periodo_ma})] Referência atual: {media_m5:.5f}")
                except Exception as e:
                    self.log(f"[ERRO PAVIS M5] {e}")
                    time.sleep(1.5)
                    continue

            # v23: range adaptativo — pavios do candle M5 em formação
            if self.USAR_NIVEIS_ATUAL and self.linhas_ativas and (agora_ts - ultimo_check_atual) >= self.ATUAL_INTERVALO:
                ultimo_check_atual = agora_ts
                self._atualizar_niveis_candle_atual(ativo, preco_atual)

            # Atualiza telemetria M1 ao vivo
            hora_str = datetime.now().strftime("%H:%M:%S")
            txt_m1 = f"M1 [{hora_str}] Preço Atual: {preco_atual:.5f} | Segundo da vela: {seg_atual:02d}s | Linhas livres: {sum(1 for l in self.linhas_ativas if not l['tocada'])}/{len(self.linhas_ativas)}"
            self.ui_tele_preco(txt_m1)

            # Monitora o primeiro toque em alguma linha marcada (no maximo 1 entrada por minuto M1)
            if chave_minuto_m1 != ultimo_minuto_operado and self.linhas_ativas:
                direcao, linha_tocada, contexto_snr = self._verificar_primeiro_toque_m1(
                    preco_atual,
                    preco_anterior,
                    max_pavio_m1=max_pavio_m1,
                    min_pavio_m1=min_pavio_m1,
                    media_m5=media_m5
                )
                if direcao and linha_tocada:
                    ultimo_minuto_operado = chave_minuto_m1

                    # Expiração sempre para o fechamento da PRÓXIMA vela M1:
                    # Antes dos 30s da vela M1 atual -> 2 minutos (fecha no fim da próxima vela)
                    # A partir dos 30s da vela M1 atual -> 1 minuto (fecha no fim da próxima vela)
                    exp_proxima_vela = 2 if seg_atual < 30 else 1
                    valor_entrada = self._valor_mao_atual(mao1, fator2, mao3)
                    nome_mao = ["1ª MÃO", f"2ª MÃO ({fator2}x)", "3ª MÃO (ÚLTIMA)"][min(self.etapa_gestao, 2)]

                    self.log(
                        f"⚡ {contexto_snr} ({linha_tocada['id']} @ {linha_tocada['preco']:.5f}) | "
                        f"Preço: {preco_atual:.5f} -> {direcao.upper()} | {nome_mao}: ${valor_entrada:.2f}"
                    )

                    lucro = self._executar_ordem_proxima_vela(ativo, valor_entrada, direcao, exp_proxima_vela)
                    if lucro is None:
                        linha_tocada["tocada"] = False
                        linha_tocada["cooldown_ate"] = time.time() + 45.0
                        self.log("❌ Ordem não executada pela corretora. Linha em cooldown de 45s e etapa da gestão mantida.")
                        preco_anterior = preco_atual
                        time.sleep(2.0)
                        continue

                    self.lucro_sessao += lucro
                    try:
                        saldo_atual = float(self.api.get_balance())
                        self.ui_saldo(saldo_atual)
                    except Exception:
                        pass

                    if lucro > 0:
                        self.wins += 1
                        self.log(f"✅ WIN ({nome_mao})! +${lucro:.2f} | Lucro Sessão: ${self.lucro_sessao:.2f}")
                        self.etapa_gestao = 0
                        self._atualizar_placar()
                        self._atualizar_label_mao()
                    elif lucro == 0:
                        self.log(f"➖ EMPATE ($0.00) | Mantendo {nome_mao} para o próximo setup.")
                        self._atualizar_label_mao()
                    else:
                        self.losses += 1
                        self.log(f"❌ LOSS ({nome_mao})! ${lucro:.2f} | Lucro Sessão: ${self.lucro_sessao:.2f}")
                        self._atualizar_placar()

                        if self.etapa_gestao == 0:
                            self.etapa_gestao = 1
                            prox_val = self._valor_mao_atual(mao1, fator2, mao3)
                            self.log(f"🔁 Aguardando próximo setup válido (Pavio M5 + Toque M1) para 2ª Mão (${prox_val:.2f})...")
                        elif self.etapa_gestao == 1:
                            self.etapa_gestao = 2
                            prox_val = self._valor_mao_atual(mao1, fator2, mao3)
                            self.log(f"🔁 Aguardando próximo setup válido (Pavio M5 + Toque M1) para 3ª e última Mão (${prox_val:.2f})...")
                        else:
                            self.log("⚠️ 3ª Mão (última mão de recuperação) encerrada. Reiniciando ciclo para 1ª Mão.")
                            self.etapa_gestao = 0

                        self._atualizar_label_mao()

                    preco_anterior = preco_atual
                    time.sleep(1.5)
                    continue

            preco_anterior = preco_atual
            time.sleep(0.3)
