# Jack — Assistente Pessoal Inteligente

**Uma plataforma Full Stack para centralizar atividades, automatizar processos e organizar a vida profissional, acadêmica e pessoal.**

**Status:** Em desenvolvimento ativo  
**Desenvolvedor:** Igor Borges Rocha

## Sobre o projeto

O Jack é um assistente pessoal inteligente desenvolvido para reunir diferentes áreas da rotina em uma única plataforma.

O objetivo é reduzir tarefas repetitivas, facilitar a tomada de decisões e automatizar processos relacionados à carreira, estudos, comunicação e organização pessoal.

A aplicação utiliza React e TypeScript no frontend, Python com FastAPI no backend e MySQL para persistência dos dados.

O projeto também prevê a utilização de inteligência artificial para análise de informações, recomendações e automação de tarefas, mantendo o usuário no controle das ações importantes.

## Tecnologias utilizadas

| Camada | Tecnologias |
|---|---|
| Frontend | React, TypeScript, Tailwind CSS |
| Backend | Python, FastAPI, Pydantic |
| Banco de dados | MySQL, SQLAlchemy |
| Autenticação | JWT, PasswordHash |
| Navegação | TanStack Router |
| Integrações | APIs REST |
| Ferramentas | Git, GitHub, VS Code, Lovable |

## Funcionalidades do Jack

### Career — Gerenciamento de carreira

- Cadastro e gerenciamento de oportunidades profissionais
- Classificação de vagas por pontuação de compatibilidade
- Organização de candidaturas
- Preferências de busca de vagas
- Busca automatizada de oportunidades
- Recomendações de vagas com base no perfil profissional
- Acompanhamento do processo seletivo
- Histórico de candidaturas

### Email — Gerenciamento de e-mails

- Centralização da caixa de entrada
- Classificação e organização de mensagens
- Geração de sugestões de respostas
- Identificação de mensagens prioritárias
- Preparação de rascunhos
- Envio de mensagens mediante aprovação

### Study — Organização acadêmica

- Gerenciamento de disciplinas e atividades
- Organização de materiais de estudo
- Planejamento de sessões de estudo
- Geração de resumos
- Acompanhamento de progresso acadêmico
- Assistência com conteúdos e exercícios

### Agenda — Organização pessoal

- Gerenciamento de compromissos
- Cadastro de tarefas e eventos
- Planejamento de atividades
- Integração planejada com calendários externos
- Lembretes e notificações

### Chat — Assistente inteligente

- Interface conversacional
- Centralização de comandos e solicitações
- Consulta de informações dos módulos
- Interação contextual com o assistente
- Planejamento de ações automatizadas

### Approvals — Sistema de aprovações

- Centralização de ações pendentes
- Revisão de operações propostas
- Aprovação ou rejeição de ações
- Controle humano sobre automações sensíveis

### Dashboard — Painel principal

- Visão geral das atividades
- Resumo de oportunidades profissionais
- Visualização de tarefas e compromissos
- Indicadores de acompanhamento
- Navegação integrada entre os módulos

## Arquitetura do sistema

O Jack utiliza uma arquitetura Full Stack dividida em frontend, backend e banco de dados.

**Frontend:** interface desenvolvida em React e TypeScript, responsável pela navegação, apresentação das informações e comunicação com as APIs.

**Backend:** API REST desenvolvida com FastAPI, responsável pela autenticação, regras de negócio e processamento de dados.

**Banco de dados:** MySQL, integrado por meio do SQLAlchemy para armazenamento e gerenciamento das informações.

**Segurança:** autenticação JWT, senhas protegidas por hash e utilização de variáveis de ambiente para credenciais.

## Estrutura do projeto

```text
pixel-perfect/
├── backend/
│   └── app/
│       ├── api/
│       ├── core/
│       ├── db/
│       ├── models/
│       ├── schemas/
│       ├── services/
│       └── main.py
├── public/
├── src/
│   ├── components/
│   ├── layouts/
│   ├── routes/
│   ├── services/
│   └── types/
├── package.json
└── README.md
```

## Status de desenvolvimento

| Funcionalidade | Status |
|---|---|
| Interface responsiva | Implementada |
| Login e autenticação JWT | Implementada |
| API REST com FastAPI | Implementada |
| Integração com MySQL | Implementada |
| Cadastro e gerenciamento de vagas | Implementada |
| Classificação de vagas por compatibilidade | Implementada |
| Estrutura dos módulos principais | Implementada |
| Automação completa de busca de vagas | Em desenvolvimento |
| Integração com e-mails reais | Planejada |
| Integração com calendários externos | Planejada |
| Assistente conversacional com IA | Em desenvolvimento |
| Automação de estudos | Planejada |
| Fluxos completos de aprovação | Em desenvolvimento |

Os status representam o estágio geral do projeto. Algumas funcionalidades implementadas ainda podem exigir melhorias, testes ou integração completa com a interface.

## Segurança e configuração do backend

Variáveis de ambiente adicionais (opcionais):

| Variável | Padrão | Efeito |
|---|---|---|
| `REGISTRATION_ENABLED` | desabilitado | `true` habilita `POST /api/users`. Desabilitado, o cadastro responde 403. |
| `REGISTRATION_TOKEN` | vazio | Se definido, o cadastro exige o mesmo valor no campo `registration_token`. |

Regras aplicadas:

- Senha de cadastro com 8 a 128 caracteres, armazenada só como hash Argon2. Respostas 422 não devolvem a senha.
- Login limitado a 5 tentativas/min por IP + e-mail e 20/min por IP; cadastro a 3/h por IP (HTTP 429).
- **Limitação em memória**: vale por processo. Com vários workers ou instâncias, cada um conta separado, e reiniciar zera os contadores. Não é proteção distribuída; para isso use Redis ou o proxy reverso. O IP é o da conexão (`X-Forwarded-For` não é considerado).
- URLs de vagas: só `http`/`https`, sem usuário/senha embutidos; inválidas são recusadas (422) na API e descartadas no crawler.
- Vaga com candidaturas não é excluída (HTTP 409); nada é apagado em cascata.
- Candidatura duplicada para a mesma vaga retorna 409.

### Testes do backend

```bash
cd backend
venv/Scripts/python -m pip install -r requirements-dev.txt
venv/Scripts/python -m pytest
```

Os testes usam SQLite em memória: `tests/conftest.py` define `DATABASE_URL=sqlite://` antes de importar a aplicação e aborta se o engine não for SQLite.

## Ambiente de teste (banco `jack_test`)

Para testes manuais sem tocar no banco real `jack_db`:

1. Crie o banco `jack_test` e um usuário MySQL **sem nenhum privilégio em `jack_db`**.
2. Crie `backend/.env.test` (já ignorado pelo Git). Regras do arquivo:
   - só são aceitas as variáveis `JACK_ENV`, `DATABASE_URL`, `JWT_SECRET_KEY`, `JWT_ALGORITHM`, `JWT_ACCESS_TOKEN_EXPIRE_MINUTES`, `REGISTRATION_ENABLED` e `REGISTRATION_TOKEN`;
   - nenhum valor pode ficar vazio (no Windows, uma variável vazia é apagada e o `.env` real preencheria o valor);
   - `JACK_ENV`, `DATABASE_URL` e `JWT_SECRET_KEY` são obrigatórias; o `JWT_SECRET_KEY` precisa ter **pelo menos 32 caracteres** e ser **diferente** do `.env` real e do que estiver definido no terminal. Sem `-NoRealEnv`, o script localiza o `.env` real pela mesma busca do `load_dotenv()` do backend (a partir das pastas `app/db` e `app/core`, subindo até a raiz do disco: sem `backend/.env`, vale um `.env` de uma pasta acima), lê com o mesmo `python-dotenv` e compara sem exibir nenhum valor; os caminhos comparados são mostrados. Com `-NoRealEnv`, essa comparação com o `.env` real não é feita (veja abaixo). Para gerar um: `venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"`;
   - cada variável aparece uma única vez;
   - comentários só em linhas próprias, começando com `#` (comentário no fim da linha é recusado);
   - aspas são opcionais, mas precisam estar dos dois lados do valor.

   ```
   JACK_ENV=test
   DATABASE_URL=mysql+pymysql://USUARIO:SENHA_URL_ENCODED@localhost:3306/jack_test?charset=utf8mb4
   JWT_SECRET_KEY=um_segredo_diferente_do_ambiente_real
   JWT_ALGORITHM=HS256
   JWT_ACCESS_TOKEN_EXPIRE_MINUTES=60
   ```

3. Valide e inicie **sempre pelo script** (as variáveis valem só para esse processo):

   ```powershell
   cd backend
   powershell -ExecutionPolicy Bypass -File .\scripts\start-test-backend.ps1 -CheckOnly
   powershell -ExecutionPolicy Bypass -File .\scripts\start-test-backend.ps1
   ```

   Se nenhum `.env` for encontrado por essa busca, o script avisa que o `JWT_SECRET_KEY` não pôde ser comparado. O script também recusa rodar se `PYTHONPATH` ou `PYTHONHOME` estiverem definidas no terminal (elas mudariam o código Python carregado); remova-as da sessão com `Remove-Item env:PYTHONPATH`.

   O script recusa iniciar se o arquivo não existir, se faltar `JACK_ENV=test` ou `DATABASE_URL`, se o banco não for exatamente `jack_test` (ou a URL citar `jack_db`), se o host não for o MySQL local ou se a porta 8000 já estiver em uso. O banco é conferido sem conectar.

4. Inicie o frontend na porta liberada no CORS: `npm run dev -- --port 8081 --strictPort`.

Isolamento do `.env` real: com `JACK_ENV=test` definido no ambiente do processo (o script acima faz isso a partir do `.env.test`), nenhum módulo do backend procura nem lê arquivos `.env` ou `.env.local` (`app/core/env_mode.py`); a configuração vem só das variáveis já definidas. Um `JACK_ENV=test` escrito apenas no `.env` real não ativa esse modo. Fora do modo de teste, o `load_dotenv()` continua funcionando como antes. Sem `-NoRealEnv`, a comparação do `JWT_SECRET_KEY` feita pelo script (passo 2) ainda lê o `.env` real.

Modo sem o `.env` real (`-NoRealEnv`): o script não abre, não lê e não compara `backend/.env` nem `backend/.env.local`, e os processos Python que ele inicia rodam com uma guarda que recusa abrir esses arquivos pelas APIs Python monitoradas. A guarda não é um sandbox (veja os limites abaixo).

```powershell
cd backend
powershell -ExecutionPolicy Bypass -File .\scripts\start-test-backend.ps1 -NoRealEnv -CheckOnly
powershell -ExecutionPolicy Bypass -File .\scripts\start-test-backend.ps1 -NoRealEnv
```

- O `JWT_SECRET_KEY` **não** é comparado com o `.env` real (o script avisa); continua comparado com o valor definido no terminal. Use um segredo próprio e aleatório.
- O arquivo precisa ser exatamente `backend/.env.test` (caminho relativo ou absoluto, `/` ou `\`, qualquer combinação de maiúsculas). São recusados: outra pasta ou outro nome, `~`, os caracteres `* ? " < > |`, prefixos `\\?\`, `\\.\` e `\??\`, caminhos de rede, raiz sem letra de unidade (como `\pasta\.env.test`), `:` fora da letra da unidade (fluxo alternativo, `C:relativo`), ponto ou espaço no fim de um componente, link, junção e arquivo com mais de um nome (hard link). O arquivo é aberto duas vezes pelo nome, sempre sem seguir links e só com compartilhamento de leitura: a primeira abertura apenas confere e fecha; a segunda confere tudo de novo, e o conteúdo é lido pelo mesmo handle conferido nessa segunda abertura. Em cada abertura, o próprio handle precisa ser de um arquivo em disco, sem atributo de pasta ou de ponto de reparse, com um único nome (`NumberOfLinks` = 1) e com caminho final (`GetFinalPathNameByHandleW`) igual a `backend\.env.test`. Por isso também é recusado quando a pasta do projeto é acessada por junção, link ou unidade substituta, ou quando outro programa está com o arquivo aberto para escrita ou exclusão.
- A validação do banco e o uvicorn rodam com `scripts/env_guard.py` instalado antes de qualquer módulo do backend (`python -I`). O `python-dotenv` é substituído por um módulo que recusa qualquer uso. A guarda recusa:
  - pelas APIs do Python: abrir (`open`, `os.open`, `io.open_code`), copiar, renomear ou mover (`shutil.copy*`, `shutil.move`, `os.rename`/`os.replace`) arquivos `.env`, `.env.*` ou com nome curto 8.3 (como `ENV~1`); criar link com `os.link`, `os.symlink` ou `_winapi.CreateJunction`, **com qualquer nome**; criar processo (`subprocess`, `os.system`, `os.popen`, `os.spawn*`, `os.exec*`, `os.startfile`, `multiprocessing`, `_winapi.CreateProcess`); e carregar com `ctypes` (`ctypes.CDLL`/`WinDLL`) um caminho `.env*`;
  - via `ctypes`, a obtenção destas funções nativas, de qualquer DLL: de arquivo `CreateFile*`, `NtCreateFile*`, `NtOpenFile*`, `ZwCreateFile*`, `ZwOpenFile*`, `ReOpenFile*`, `OpenFile`, `_lopen`, `_lcreat`, `OpenFileById`, `CopyFile*`, `PrivCopyFile*`, `MoveFile*`, `ReplaceFile*`, `CreateHardLink*`, `CreateSymbolicLink*`, `LoadLibrary*` e `LoadPackagedLibrary*`; de processo `CreateProcess*`, `ShellExecute*`, `WinExec*`, `NtCreateProcess*`, `NtCreateUserProcess*`, `ZwCreateProcess*`, `ZwCreateUserProcess*`, `RtlCreateUserProcess*` e, da biblioteca C, `system`, `_wsystem`, `_popen`, `_wpopen`, `_spawn*`, `_wspawn*`, `_exec*` e `_wexec*`; e ainda `GetProcAddress`, `LdrGetProcedureAddress` e qualquer obtenção por número (ordinal), que dariam acesso a qualquer função sem passar pelo nome;
  - só na validação: `connect`/`sendto` de rede.

  A detecção de `.env` é só por texto, sem consultar o disco.
- Limites da proteção: a guarda é um audit hook dentro do próprio processo Python. Ela cobre as APIs e funções listadas acima, mas **não é um sandbox**:
  - não vê leituras feitas por código nativo (extensões C ou DLLs que abram arquivos por conta própria);
  - não cobre COM (por exemplo, `IFileOperation` ou WMI) nem funções do shell que não estão na lista (por exemplo, `SHFileOperationW` ou `URLDownloadToFileW`);
  - qualquer outra função nativa não listada continua disponível via `ctypes`;
  - pode ser desativada por código malicioso no mesmo processo;
  - na rede, não cobre resolução de nomes (DNS) nem `bind`.

  Serve para impedir leituras acidentais do `.env` real, não para conter código hostil. Também não detecta um `.env.test` que seja cópia do `.env` real com um único nome.
- A validação só passa se a guarda terminar com todos os contadores em zero (`dotenv`, `arquivo`, `processo`, `rede`, `erro_hook`), mesmo que o código tenha engolido o erro. O servidor (`scripts/guarded_uvicorn.py`: host `127.0.0.1`, um único processo, sem `--env-file`) encerra na hora, com o código 78, na primeira tentativa proibida.
- Não aceita `-RealEnvFile` nem `-DotenvCallers`. Sem `-NoRealEnv`, o script se comporta como antes.

Proteções no backend (`app/db/database.py`): com `JACK_ENV=test`, `DATABASE_URL` é obrigatória e precisa apontar para o MySQL **local** no banco `jack_test`, sem parâmetros que troquem o banco. Hosts aceitos, escritos exatamente assim: `localhost`, `127.0.0.1` ou `[::1]` (qualquer porta); variantes como `LOCALHOST`, `localhost.`, `127.1` ou host vazio são recusadas. Em `development`, `production` ou sem `JACK_ENV`, o host não é restringido; a recusa ocorre antes de criar o engine. Valores de `JACK_ENV` aceitos: `test`, `development`, `production` ou ausente; qualquer outro valor impede a inicialização. Os testes automatizados (`pytest`) usam sempre SQLite e ignoram `JACK_ENV`.

## Objetivos futuros

O desenvolvimento do Jack busca evoluir a plataforma para um assistente capaz de executar fluxos de trabalho completos, integrar serviços externos e oferecer recomendações personalizadas.

Entre as próximas etapas estão a expansão das automações, a integração com provedores externos, a evolução do assistente conversacional e a implementação de testes automatizados.

## Autor

**Igor Borges Rocha**

Estudante de Análise e Desenvolvimento de Sistemas, com interesse em desenvolvimento Full Stack, análise de dados, inteligência artificial e automação.

**GitHub:** https://github.com/Igorborges12

**Repositório:** https://github.com/Igorborges12/pixel-perfect

---

*Jack é um projeto pessoal desenvolvido para aprendizado prático, experimentação tecnológica e construção de portfólio profissional.*