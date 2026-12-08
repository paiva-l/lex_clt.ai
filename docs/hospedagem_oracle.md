# LexIA na Oracle Cloud (Always Free)

Passo a passo para pôr o serviço do LexIA no ar numa máquina gratuita da Oracle Cloud, com HTTPS.

## Como fica

- **Máquina:** uma VM **Ampere A1** (ARM) com 4 núcleos, 24 GB de RAM e Ubuntu 24.04, dentro do plano Always Free. Fica ligada o tempo todo e o disco é permanente.
- **Na VM:** roda o que já existe no repositório. O banco usa o `compose.pgvector.yaml`, restaurado uma vez a partir do dump, e o serviço usa o `Dockerfile` e o `compose.servico.yaml`.
- **Na frente do serviço:** o **Caddy**, que pega o certificado HTTPS sozinho. Sem domínio próprio, o endereço fica `IP-DA-VM.sslip.io`, sem precisar registrar nada.
- **O LLM vem por API:** o Qwen3 14B no OpenRouter, com a mesma configuração do teste de 08/12/2026 (`docs/hospedagem_hf_spaces.md`, "Como fica"). A VM não tem GPU.
- **Senha:** opcional. Com `--usuario-web`, a página pede usuário e senha. É o jeito de deixar o app no ar "privado por enquanto".

Tudo é feito pelo script `deploy/oracle/instalar_oracle.sh`, que pode rodar de novo sem estragar o que já está pronto.

## Limitações (ler antes)

- **A resposta deve levar de 30 a 60 s.** É estimativa: o reranker roda nos 4 núcleos ARM, e no seu PC ele leva de 15 a 50 s. O modelo pela API leva alguns segundos.
- **Não é a v3.6 congelada:** o modelo é o 14B. Ver `docs/hospedagem_hf_spaces.md`, "Limitações".
- **Sem senha, qualquer pessoa com o endereço usa o app** e gasta o crédito do OpenRouter. O limite é de 20 perguntas por pessoa por hora, além do limite de crédito da chave.
- **As condições do plano gratuito mudam.** As regras citadas aqui são as conhecidas em dezembro de 2026; o Hugging Face, por exemplo, passou a cobrar pelos Spaces com Docker. Confira na hora do cadastro.

## Passo 1: criar a conta

1. Em https://www.oracle.com/cloud/free/, clique em **Start for free**.
2. **Home region:** escolha **Brazil East (São Paulo)** ou **Brazil Southeast (Vinhedo)**. A região não pode ser trocada depois, e as máquinas gratuitas só podem ser criadas nela.
3. **Cartão de crédito:** a Oracle pede só para verificação. Contas Always Free não são cobradas. Não faça o upgrade para "Pay As You Go" sem decidir antes, porque a partir daí o uso acima do gratuito passa a ser cobrado.

## Passo 2: criar a máquina

No console, vá em **Compute → Instances → Create instance**:

| Campo | Valor |
|---|---|
| Name | `lexia` |
| Image | **Canonical Ubuntu 24.04** (a versão para aarch64 aparece quando o shape é ARM) |
| Shape | **Ampere → VM.Standard.A1.Flex**, com **4 OCPUs** e **24 GB** de memória |
| Networking | criar uma VCN nova com **subnet pública** e marcar **Assign a public IPv4 address** |
| SSH keys | **Generate a key pair for me** e **baixe a chave privada** (`.key`). Sem ela, não há como entrar na máquina. |
| Boot volume | **100 GB** (o gratuito vai até 200 GB no total) |

Se aparecer **"Out of capacity for shape VM.Standard.A1.Flex"**, a região está sem vaga naquele momento. Tente outro *Availability domain*, se houver, ou tente de novo mais tarde. Às vezes leva dias.

Anote o **Public IPv4 address** da máquina.

## Passo 3: abrir as portas 80 e 443 na rede

Na página da instância, abra a **subnet** e depois a **Default Security List**. Em **Add Ingress Rules**, crie duas regras:

| Source CIDR | IP Protocol | Destination port |
|---|---|---|
| `0.0.0.0/0` | TCP | `80` |
| `0.0.0.0/0` | TCP | `443` |

A porta 22 (SSH) já vem aberta. O firewall dentro da VM é aberto pelo script.

## Passo 4: entrar na máquina

No PowerShell do seu computador, troque o caminho da chave e o IP:

```powershell
icacls C:\Users\LAISA\Downloads\ssh-key-lexia.key /inheritance:r /grant:r "$($env:USERNAME):R"
ssh -i C:\Users\LAISA\Downloads\ssh-key-lexia.key ubuntu@IP-DA-VM
```

O `icacls` deixa a chave legível só para você. Sem isso, o SSH do Windows recusa a chave.

## Passo 5: copiar o dump e a configuração

Ainda no PowerShell do seu computador, numa janela separada:

```powershell
$k = "C:\Users\LAISA\Downloads\ssh-key-lexia.key"
scp -i $k C:\Users\LAISA\lexia_backup\lex_clt.dump C:\Users\LAISA\lexia_backup\lex_clt.dump.sha256 ubuntu@IP-DA-VM:~/
scp -i $k C:\Users\LAISA\OneDrive\Documentos\lex_clt.ai\.env.servico.local ubuntu@IP-DA-VM:~/
```

O dump tem 2,1 GB, então a cópia depende da velocidade de envio da sua internet. O `.env.servico.local` leva as chaves do OpenRouter e do DataJud e a configuração do modelo. Ele só vai para a VM e não entra no Git.

## Passo 6: instalar

Na VM, pelo SSH:

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/paiva-l/lex_clt.ai.git
cd lex_clt.ai
sudo bash deploy/oracle/instalar_oracle.sh --usuario-web lexia
```

- Com `--usuario-web lexia`, o script pede uma senha, e a página só abre com o usuário `lexia` e essa senha. Sem essa opção, o app fica aberto a qualquer pessoa.
- Com um domínio próprio já apontado para o IP da VM, acrescente `--dominio seu.dominio.com.br`.

O script:
1. instala o Docker;
2. abre as portas 80 e 443 no firewall da VM;
3. cria a senha do banco e confere o `.env.servico.local`. Acrescenta o endereço do OpenRouter e o `LEXIA_CONFIAR_PROXY=1`, para o limite por pessoa funcionar atrás do Caddy;
4. sobe o banco, confere o SHA-256 do dump, restaura e confere as contagens (65.086, 303.257, 1.268 e 1.493 registros) e as visões lexicais;
5. constrói a imagem do serviço e sobe o serviço;
6. instala o Caddy com HTTPS;
7. mostra o endereço.

**Tempo:** a primeira vez leva uns 30 a 60 minutos, a maior parte na restauração do banco e na construção da imagem. No fim aparece o endereço, por exemplo `https://129-151-10-20.sslip.io`.

Depois que funcionar, apague o dump da VM para liberar espaço: `rm ~/lex_clt.dump`.

## Atualizar

Na VM:

```bash
cd ~/lex_clt.ai && git pull
sudo docker compose --env-file .env.pgvector.local -f compose.pgvector.yaml -f compose.servico.yaml up -d --build
```

- **Banco novo:** copie o dump novo (passo 5) e rode `sudo bash deploy/oracle/instalar_oracle.sh --dump ~/lex_clt.dump`. A restauração só acontece se as contagens mudarem. Se o dump novo tiver as mesmas contagens, apague antes os esquemas.
- **Trocar a senha da página:** rode o script de novo com `--usuario-web`.
- **Tirar a senha:** rode o script de novo sem `--usuario-web`.

## Problemas comuns

| Sintoma | Causa provável |
|---|---|
| O navegador não abre o endereço | As portas 80 e 443 não estão na Security List (passo 3). |
| Erro de certificado nos primeiros segundos | O Caddy ainda está pegando o certificado. Espere um pouco e recarregue. |
| `o serviço não respondeu` | Veja `sudo docker compose -f compose.pgvector.yaml -f compose.servico.yaml logs lexia`. |
| A pergunta volta com erro | Veja o log do serviço. Pode ser a chave ou o crédito do OpenRouter. |
| `restauração não confere` | O dump está incompleto. Confira o SHA-256 e copie de novo. |

## Custos e privacidade

- **A máquina, o disco e o tráfego são gratuitos** no Always Free. O custo é o do LLM pela API. Mantenha um limite de crédito na chave do OpenRouter.
- **As perguntas vão para o provedor da API.** O registro técnico (`logs/lexia_registro.jsonl`, na VM) não grava o texto das perguntas.
- **A VM só tem o banco público** (leis, súmulas e precedentes) e as chaves do `.env.servico.local`. Não copie para ela nada de `output/`.
