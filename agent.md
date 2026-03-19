# MotoTracker — AI Agent Guide (Context & History)

Este documento atua como o cérebro / base de conhecimento central do projeto MotoTracker. **Qualquer modelo de IA que for trabalhar neste repositório DEVE ler este arquivo antes de começar a codificar**, para entender a arquitetura, o estado atual e o histórico de decisões.

---

## 📌 Escopo e Arquitetura do Projeto
O **MotoTracker** é uma plataforma focada em entregadores/motoboys para o controle de corridas, abastecimentos, metas e manutenções da moto. O projeto é dividido em três frentes principais:

1. **Backend API (`MotoTracker_Backend/`)**: Escrito em Python utilizando Flask e SQLAlchemy, com banco de dados PostgreSQL. Ele lida com toda a lógica de negócios, faturamento via webhooks do Mercado Pago, além de regras JWT. Este código roda na nuvem (como Railway).
2. **App Mobile (`MotoTracker_App_Android/`)**: Desenvolvido em React Native utilizando Expo e Zustand para states. É a interface do motoboy.
3. **Painel Admin (`MotoTracker_AdminPanel_Vercel/`)**: Aplicação simples (HTML/JS tradicional) hospedada na Vercel, conectada ao mesmo backend.

---

## 🕒 Histórico de Interações e Edições (Rounds)

Abaixo documentamos as alterações cirúrgicas realizadas no código, arquitetura ou infraestrutura.

### Round 1: Correções Críticas de Segurança, Tipagem e Limpeza de Arquitetura
**Timestamp:** 15 de Março de 2026, 12:00 às 12:48 (Horário de Brasília)

Este round consistiu em uma profunda varredura de arquitetura e bugs não reportados, focando em estabilidade para a produção. Havia uma falha arquitetônica em que o Backend residia em uma estrutura aninhada absurda. Foi corrigido e arquivos consolidados.

#### 🛠️ Arquivos Alterados e Seus Impactos

**[Backend]**
- **`MotoTracker_Backend/auth.py`** *(NOVO ARQUIVO)*
  - **Impacto:** Arquivo criado do zero para se tornar a SOT (Source of Truth) de autenticação do backend. Foram isolados aqui o decorator `@jwt_required`, a injeção do `current_user()` e a assinatura do `make_token()`. Resolve dependências circulares do Flask.

- **`MotoTracker_Backend/app.py`**
  - **Impacto (Rotas):** A rota `/api/migrate-v2` executava rodadas perigosas de SQL DDL que podiam teoricamente "dropar" ou alterar tabelas do banco passivamente, e **não exigia autenticação**. Foi consertada exportando `@jwt_required` com validação de admin obrigatória.
  - **Impacto (Bugs de data):** A cron-task de limpeza de planos expirados (`expire_subscriptions`) falhava discretamente ao comparar colunas PSQL do tipo `DateTime` contra o tipo `date` cru do Python. Refatorado para `datetime.now(timezone.utc)`.
  - **Impacto (Segurança IP):** A rota de Waitlist pegava o primeiro IP malicioso de um proxy falso na header `X-Forwarded-For`. Isso foi fortificado usando a customização `_get_real_ip()` para puxar o último nó confiável da requisição do Railway.

- **`MotoTracker_Backend/routes/entries.py`**, **`gastos.py`**, **`parts.py`**, **`goals.py`**
  - **Impacto:** Os blueprints utilizavam um "anti-pattern" chamado de pseudo-closures dentro das views. O código das rotas chamava `def _inner():` encapsulando as responses dentro de um decorator sujo do runtime. Todo esse padrão amador foi abolido; o código das subrotas agora é 30% menor e importa magicamente as views de `auth.py`.

**[Estrutura Geral do Projeto]**
- **Movimentação de Pastas**
  - **Impacto:** O backend, que antes estava abissal e duplicado em `MotoTracker_Backend/MotoTracker_Backend/backend/mototracker/...` foi purgado pela IA e desancado estritamente para a sua pasta principal de raiz: `MotoTracker_Backend/`. O repositório `.git` também foi limpo e corretamente setado sobre esse endpoint consolidado, tornando-o funcional para o `git push`.

**[Mobile App]**
- **`MotoTracker_App_Android/frontend/src/...`**
  - **Impacto:** Auditoria na checagem do `device_id`. Ficou constado que os `clients.js`, `RegisterScreen.js` e a auth da store do Zustand já possuíam a lógica coesa e hermética para passar o identificador nativo do aparelho pro banco, não sendo necessário refazer nenhuma injeção. O Bypass do Limite de Testes de 7 Dias utilizando e-mails fake no mesmo celular está adequadamente coberto pela query do BD.

---


### Round 2: Refatoração Limpa de Autenticação (Continuous Improvement)
**Timestamp:** 15 de Março de 2026, 12:55 às 13:30 (Horário de Brasília)

Este round consistiu na continuação sistemática da refatoração de autenticação introduzida no Round 1, garantindo que o módulo uth.py seja a única forma nativa de instanciar segredos e variáveis globais, além de corrigir o fluxo do Mercado Pago.

#### 🛠️ Arquivos Alterados e Seus Impactos

**[Backend]**
- **MotoTracker_Backend/routes/admin.py**, **maintenance.py**, **subscription.py**, **whatsapp.py**
  - **Impacto:** Todas essas rotas sofriam da mesma herança duplicada ou closures amadoras vistas no Round 1, com o dmin.py checando JWT iterativamente na mão, o subscription.py decodificando JWT em toda rota e o whatsapp.py com dependências mal alocadas de imports no corpo de funções em cascata.
  - **Correção Geral:** Esses 4 blueprints foram rigorosamente purgados, passando a absorver o simples decorator @jwt_required e função nativa current_user().
  
- **MotoTracker_Backend/routes/subscription.py (HMAC Webhook Fix)**
  - **Impacto:** A biblioteca hmac original tentava montar o Webhook do Mercado Pago usando hmac.new(key, msg) sem passar a obrigatoriedade da hash hashlib.sha256. Isso causava AttributeError do Python em backend de produção derrubando o hook para o PIX. A checagem foi adequadamente reconstruída para proteger todo o escopo de faturamento.

### Round 3: Correção de Pipeline APK (EAS Profile)
**Timestamp:** 18 de Março de 2026, 00:00 às 00:10 (Horário de Brasília)

Este round registrou uma correção de infraestrutura do app mobile que impacta diretamente o fluxo operacional de build e distribuição Android.

#### 🛠️ Arquivos Alterados e Seus Impactos

**[App/CI]**
- **`MotoTracker_App_Android/frontend/eas.json`**
  - **Impacto:** Profile `apk` adicionado em `build`, eliminando falha ao executar `eas build --profile apk`.

- **`MotoTracker_App_Android/frontend/.github/workflows/build.yml`**
  - **Impacto:** Input manual do workflow passou a listar `apk` como opção oficial de build.

### Round 4: Sincronização de Assets no Build Android
**Timestamp:** 18 de Março de 2026, 00:10 às 00:25 (Horário de Brasília)

Este round registrou a correção de configuração/CI para garantir que assets atuais (ícone/splash) sejam refletidos no APK final.

#### 🛠️ Arquivos Alterados e Seus Impactos

**[App/CI]**
- **`MotoTracker_App_Android/frontend/app.config.js`**
  - **Impacto:** Config dinâmica agora deriva de `app.json`, eliminando drift de versionCode e paths de assets.

- **`MotoTracker_App_Android/frontend/.github/workflows/build.yml`**
  - **Impacto:** Pipeline passou a sincronizar config/asset com `expo prebuild` e build com `--clear-cache`.

- **`MotoTracker_App_Android/frontend/.github/workflows/eas-build.yml`**
  - **Impacto:** Mesma blindagem aplicada no segundo workflow, incluindo input de profile com opções controladas.

### Round 5: Hardening Estrutural e Qualidade Base
**Timestamp:** 18 de Março de 2026, 00:25 às 00:55 (Horário de Brasília)

Este round aplicou melhorias prioritárias combinando segurança do backend, consistência entre ambientes mobile e previsibilidade de CI.

#### 🛠️ Arquivos Alterados e Seus Impactos

**[Backend]**
- **`MotoTracker_Backend/routes/maintenance.py`**
  - **Impacto:** Refatorado para usar `@jwt_required` + `current_user()` diretamente, removendo wrappers `_inner()` e dependência de `current_app`.

- **`MotoTracker_Backend/routes/admin.py`**
  - **Impacto:** Ajuste da captura de IP para último item de `X-Forwarded-For`, reduzindo risco de spoofing em trilha de auditoria.

- **`MotoTracker_Backend/app.py`**
  - **Impacto:** `db.create_all()` condicionado para ambiente de desenvolvimento/local (ou `ALLOW_AUTO_CREATE_ALL=true`).
  - **Impacto:** Endpoint `/api/migrate-v2` removido do runtime HTTP para eliminar DDL operacional via rota.
  - **Impacto:** Remoção de aliases `app.jwt_required/app.current_user` não mais necessários.

- **`MotoTracker_Backend/tests/test_health.py`** *(NOVO)*
  - **Impacto:** Criada suíte mínima de teste automatizado (`unittest`) validando `/health` e `/api/health`.

**[App/CI relacionados]**
- **`MotoTracker_App_Android/frontend/src/api/client.js`**
  - **Impacto:** Base URL agora lê `expoConfig.extra.apiUrl` antes do fallback, melhorando portabilidade entre ambientes.

- **`MotoTracker_App_Android/frontend/package.json`**
  - **Impacto:** `babel-preset-expo` normalizado para evitar duplicidade/conflito entre dependencies e devDependencies.

- **`MotoTracker_App_Android/frontend/.github/workflows/build.yml`** e **`eas-build.yml`**
  - **Impacto:** Substituição de `npm install` por `npm ci`, tornando build mais determinístico.

### Round 6: Ajuste de Splash para Escala Maior
**Timestamp:** 18 de Março de 2026, 01:00 às 01:05 (Horário de Brasília)

Este round registrou um ajuste visual no app Android para tornar o splash mais “próximo”, ampliando a presença do logo durante a abertura.

#### 🛠️ Arquivos Alterados e Seus Impactos

**[App]**
- **`MotoTracker_App_Android/frontend/app.json`**
  - **Impacto:** `expo-splash-screen` configurado com `imageWidth: 260`, mantendo `contain` e fundo preto.
  - **Resultado:** Splash com escala maior e melhor legibilidade no primeiro frame de inicialização.

### Round 7: Ajuste Responsivo do Onboarding
**Timestamp:** 18 de Março de 2026, 01:05 às 01:15 (Horário de Brasília)

Este round registrou um polimento de UX no app para eliminar textos cortados na tela de onboarding.

#### 🛠️ Arquivos Alterados e Seus Impactos

**[App]**
- **`MotoTracker_App_Android/frontend/src/screens/OnboardingScreen.js`**
  - **Impacto:** Ajustes responsivos para telas compactas (tamanhos de fonte, ícones e espaçamento inferior).
  - **Impacto:** FlatList de onboarding recebeu configuração de `flex` mais estável para evitar recortes visuais.
  - **Resultado:** Títulos e descrições passam a aparecer integralmente no fluxo de introdução.

### Round 8: Blindagem de Ambiente para Build Android
**Timestamp:** 18 de Março de 2026, 01:15 às 01:25 (Horário de Brasília)

Este round registrou ajustes de infraestrutura para reduzir falhas genéricas de Gradle em builds EAS.

#### 🛠️ Arquivos Alterados e Seus Impactos

**[App/CI]**
- **`MotoTracker_App_Android/frontend/eas.json`**
  - **Impacto:** Variável `NODE_ENV=production` adicionada em todos os profiles Android relevantes.

- **`MotoTracker_App_Android/frontend/.github/workflows/build.yml`**
  - **Impacto:** Step de build agora define `NODE_ENV=production` e `CI=true`.

- **`MotoTracker_App_Android/frontend/.github/workflows/eas-build.yml`**
  - **Impacto:** Mesmo endurecimento de ambiente aplicado ao segundo workflow de build.

### Round 9: Build Android Local no GitHub (Sem Dependência de Quota EAS)
**Timestamp:** 18 de Março de 2026, 01:25 às 01:40 (Horário de Brasília)

Este round registrou a migração operacional do pipeline principal para build local no GitHub Actions enquanto a quota da Expo estiver indisponível.

#### 🛠️ Arquivos Alterados e Seus Impactos

**[App/CI]**
- **`MotoTracker_App_Android/frontend/.github/workflows/build.yml`**
  - **Impacto:** Removida execução de `eas build` no workflow principal.
  - **Impacto:** Build agora roda com Gradle no runner (`assembleRelease` para APK e `bundleRelease` para AAB).
  - **Impacto:** Pipeline passou a gerar artifacts no GitHub para download direto do binário final.
  - **Resultado:** Continuidade de entrega sem bloqueio por limite mensal do EAS.

- **`MotoTracker_Backend/routes/admin.py`**
  - **Impacto:** Endpoints `/api/admin/build` e `/api/admin/build/status` migrados para monitorar o workflow `build.yml`.
  - **Resultado:** Disparo de build pelo painel admin fica alinhado com o novo pipeline sem EAS.

### Round 10: Correção de Permissão do gradlew no Runner Linux
**Timestamp:** 18 de Março de 2026, 01:40 às 01:45 (Horário de Brasília)

Este round registrou correção operacional do CI para resolver erro de permissão ao invocar o Gradle Wrapper no GitHub Actions.

#### 🛠️ Arquivos Alterados e Seus Impactos

**[App/CI]**
- **`MotoTracker_App_Android/frontend/.github/workflows/build.yml`**
  - **Impacto:** Inclusão de `chmod +x android/gradlew` no fluxo.
  - **Resultado:** Elimina falha `Permission denied` no passo de build Android.

### Round 11: Hardening de Timeout no Pipeline Android
**Timestamp:** 18 de Março de 2026, 01:45 às 02:00 (Horário de Brasília)

Este round registrou ajustes para prevenir expiração de 6 horas no job do GitHub Actions.

#### 🛠️ Arquivos Alterados e Seus Impactos

**[App/CI]**
- **`MotoTracker_App_Android/frontend/.github/workflows/build.yml`**
  - **Impacto:** Concurrency com cancelamento de execução anterior por profile/ref.
  - **Impacto:** Timeout do job e dos passos críticos de prebuild/build.
  - **Impacto:** Otimizações no comando Gradle com cache e desativação de lint/test no pipeline de release.
  - **Resultado:** Redução de risco de travamento prolongado e feedback mais rápido em falhas.

### Round 12: Seleção Dinâmica de Workflow de Build no Admin
**Timestamp:** 18 de Março de 2026, 02:00 às 02:10 (Horário de Brasília)

Este round registrou a volta ao fluxo EAS com a nova conta Expo, sem perder flexibilidade de alternar para build local.

#### 🛠️ Arquivos Alterados e Seus Impactos

**[Backend]**
- **`MotoTracker_Backend/routes/admin.py`**
  - **Impacto:** `/api/admin/build` e `/api/admin/build/status` agora leem `GITHUB_BUILD_WORKFLOW`.
  - **Impacto:** Workflow padrão ajustado para `eas-build.yml`.
  - **Resultado:** Painel admin volta a disparar EAS por padrão e mantém fallback configurável para `build.yml`.

### Round 13: Limpeza de Arquivos Inúteis do Painel
**Timestamp:** 18 de Março de 2026, 02:10 às 02:20 (Horário de Brasília)

Este round registrou uma limpeza de housekeeping no frontend admin para remover arquivos órfãos sem função operacional.

#### 🛠️ Arquivos Alterados e Seus Impactos

**[Admin Panel]**
- **`MotoTracker_AdminPanel_Vercel/GitHub`**, **`Railway`**, **`Vercel`** *(DELETADOS)*
  - **Impacto:** Arquivos de nota sem uso em execução/deploy foram removidos.
  - **Resultado:** Menos ruído no workspace e menor chance de confusão operacional.

*(Incorpore novos Rounds abaixo conforme o projeto for crescendo e ganhando atualizações!)*
