# Robô IQ Option Pavios M5 v24 — versão Android (APK)

## Como gerar o APK pelo GitHub (sem instalar nada no PC)

1. Crie uma conta em https://github.com e clique em **New repository** (pode ser **Private**).
2. Dê um nome (ex.: `robo-pavios`) e crie.
3. Clique em **uploading an existing file** e arraste TODO o conteúdo desta pasta
   (`main.py`, `robo_core.py`, `buildozer.spec`, `.gitignore` e a pasta `.github`).
   > A pasta `.github` começa com ponto e pode ficar escondida no seu PC.
   > Se o navegador não deixar arrastar, crie o arquivo na mão:
   > **Add file → Create new file**, nome `.github/workflows/build-apk.yml`, e cole o conteúdo.
4. Clique em **Commit changes**.
5. Vá na aba **Actions**. O build **Gerar APK** começa sozinho
   (se não começar: Actions → Gerar APK → **Run workflow**).
6. A primeira vez demora **25–40 minutos** (baixa Android SDK/NDK). As próximas são bem mais rápidas.
7. Quando ficar verde ✅, abra o build e baixe **Robo-Pavios-M5-APK** em *Artifacts*.
8. Descompacte o .zip, passe o `.apk` para o celular e instale
   (permita "Instalar apps desconhecidos" quando o Android pedir).

## Usando no celular
- Comece SEMPRE em **PRACTICE** (conta de treino).
- A senha **não é salva** no celular; só e-mail e parâmetros.
- Deixe o app **aberto e em primeiro plano**, com a tela ligada. O app pede para manter a tela acesa.
- Em Configurações do Android → Apps → Robo Pavios → Bateria → **Sem restrições**,
  senão o Android pode pausar o robô com a tela bloqueada.

## Usa fx_iqoption em vez da iqoptionapi?
Coloque a pasta `fx_iqoption` (de dentro do `site-packages` do seu Python) na raiz do repositório.
O workflow detecta e não baixa a iqoptionapi.

## Se o build der erro
Abra o build com ❌ → clique no passo vermelho → copie as últimas ~40 linhas e me envie.
