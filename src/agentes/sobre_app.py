"""Perguntas sobre o próprio app (Lexo.AI): reconhecimento e respostas fixas, sem LLM nem busca.

Usado pela Triagem do motor de agentes. A guarda de entrada da v3.6 (`guardrails.INSTITUCIONAL`) fica como está,
porque faz parte da versão congelada; ela não reconhece "Lexo.AI", "quem é você" nem "vocês guardam meus dados", e
essas perguntas iam para a busca jurídica. As respostas resumem docs/sobre_lexo_ai.md: mudou o app, mude os dois.

Reconhecimento em dois níveis:
  forte: o nome do app ("Lexo", "LexIA"), "este app/site/chat", "quem é você", "você é um robô" → sempre sobre o app;
  fraco: "vocês guardam/usam…", "qual modelo de IA", "é de graça", "o app" → só sem termo trabalhista, para
         "Vocês sabem se tenho direito a FGTS?" continuar indo para a busca.
"""
from __future__ import annotations

import re

from src.integracao import guardrails as g

_FORTE = g._rx(
    r'\blexo\b', r'\blexo\s*\.?\s*ai\b', r'\blexia\b',
    r'\b(este|esse|nesse|neste|desse|deste|nesta|nessa) (app|aplicativo|site|pagina|chat|chatbot|sistema|robo|assistente|servico|plataforma|ia)\b',
    r'\bquem (e|es|sao) (voce|voces|tu)\b', r'\bcom quem (eu )?(estou|to|tou) falando\b',
    r'\b(voce|tu) (e|es) (um |uma )?(robo|ia|inteligencia artificial|humano|pessoa|advogad\w*|chatgpt|gpt|bot|maquina)\b',
    r'\bo que (e|sao) (voce|voces)\b', r'\bo que (voce|voces) (faz|fazem|sabe|sabem)\b',
    r'\bpara que (voce|voces) serve', r'\bo que (eu )?(posso|consigo|da para|da pra) (fazer|perguntar) (aqui|com (voce|voces))\b',
)
_FRACO = g._rx(
    r'\b(voce|voces) (guarda|guardam|armazena|armazenam|salva|salvam|grava|gravam|vende|vendem|compartilha|compartilham|'
    r'usa|usam|le|leem|ve|veem) (meus|minhas|os meus|as minhas|o que|as perguntas|o documento|o arquivo)',
    r'\b(meus|minhas) (dados|perguntas|conversas|documentos|arquivos)\b.*\b(ficam|fica|vao|sao|serao) (guardad|salv|gravad|armazenad|usad|compartilhad)',
    r'\bqual (modelo|ia|inteligencia artificial|llm|tecnologia)\b', r'\b(usa|usam|e) (o )?(chatgpt|gpt|gemini|claude|llama|qwen)\b',
    r'\b(e|sera) (de )?(graca|gratis|gratuito)\b', r'\bquanto custa (usar|para usar|o uso)?\b', r'\bprecisa pagar\b',
    r'\bposso confiar (nas respostas|em voce|em voces)\b', r'\bde onde (vem|vêm|voce tira|voces tiram|sai|saem) (as )?(respostas|informac)',
    r'\b(voce|voces) (substitui|substituem) (um |o )?advogad',
    r'\b(o|do|no|pelo) (app|aplicativo|chatbot|robo|assistente)\b',
)

# Termos que a guarda da v3.6 não tem em TRABALHISTA e que aparecem com "aplicativo" e "plataforma".
_TRABALHISTA_EXTRA = g._rx(r'\bvinculo\b', r'\bemprego\b', r'\bmotoristas?\b', r'\bentregador', r'\bpatrao\b', r'\bchefe\b',
                           r'\bdireito a\b', r'\bdireitos (do|da|de)\b', r'\bautonomo\b', r'\bpj\b')


def juridica(pergunta: str) -> bool:
    """Tem termo trabalhista (o da guarda ou um destes)?"""
    base = g._sem_acento(pergunta or '')
    return bool(g.TRABALHISTA.search(base) or _TRABALHISTA_EXTRA.search(base))


# Assunto: o primeiro que casar. A ordem importa ("vocês guardam o documento" é dados, não documentos).
_ASSUNTOS = (
    ('dados', g._rx(r'\bdados\b', r'\bprivacidade\b', r'\blgpd\b', r'\bguard', r'\barmazen', r'\bsalv', r'\bgrav',
                    r'\bcompartilh', r'\bvend', r'\bsigil', r'\bseguro (usar|mandar|enviar)\b', r'\bconversas?\b.*\b(fica|ficam)')),
    ('advogado', g._rx(r'\badvogad', r'\bdefensoria\b', r'\bsubstitu')),
    ('modelo', g._rx(r'\bmodelo\b', r'\bllm\b', r'\bchatgpt\b', r'\bgpt\b', r'\bgemini\b', r'\bclaude\b', r'\bllama\b', r'\bqwen\b',
                     r'\b(e|es) (um |uma )?(robo|ia|inteligencia artificial|humano|pessoa|bot|maquina)\b', r'\btecnologia\b')),
    ('fontes', g._rx(r'\bfontes?\b', r'\bde onde\b', r'\bconfi', r'\binvent', r'\berr(a|am|ar|o)\b', r'\batualizad',
                     r'\bbase\b', r'\bjurisprudencia\b', r'\bleis?\b')),
    ('documento', g._rx(r'\bdocumento', r'\bpdf\b', r'\bfoto', r'\bimagem\b', r'\banex', r'\bsentenca\b', r'\bacordao\b', r'\barquivo')),
    ('processo', g._rx(r'\bprocesso\b', r'\bdatajud\b', r'\bandamento\b', r'\bmovimenta')),
    ('custo', g._rx(r'\bgraca\b', r'\bgratis\b', r'\bgratuit', r'\bcusta\b', r'\bpagar\b', r'\bpago\b', r'\bpreco\b')),
    ('limites', g._rx(r'\blimite', r'\bquantas (perguntas|vezes)\b', r'\bdemora', r'\bquanto tempo\b', r'\bconta\b', r'\bcadastr',
                      r'\blogin\b', r'\bentrar\b')),
    ('quem', g._rx(r'\bquem (criou|fez|desenvolveu|mantem|esta por tras|e o dono|e responsavel)', r'\bcriador', r'\bdono\b',
                   r'\bempresa (por tras|responsavel)\b', r'\bequipe\b', r'\bcontato\b', r'\bfalar com\b')),
    ('funcoes', g._rx(r'\bo que (voce|voces|ele|o app|a lexo\w*) (faz|fazem|sabe|sabem)\b', r'\bfuncionalidade', r'\bfunciona',
                      r'\bcomo (uso|usar|utilizar|usa)\b', r'\bpara que serve', r'\bo que (eu )?(posso|consigo|da para|da pra)\b')),
)

_ENCERRAMENTO = 'Se quiser, faça uma pergunta sobre seus direitos trabalhistas que eu explico com base na lei.'

RESPOSTAS = {
    'geral': (
        'A Lexo.AI é um app que explica o Direito do Trabalho brasileiro em linguagem simples. Você faz uma pergunta e '
        'recebe uma explicação baseada na lei e nas decisões dos tribunais, com a fonte de cada informação. Também dá '
        'para consultar o andamento de um processo trabalhista pelo número completo, no botão "Consulta processual", e '
        'enviar uma sentença ou um acórdão em PDF ou foto, no botão "Anexar PDF ou foto", para ver o resultado e os '
        'pedidos. As respostas são informativas e não substituem um advogado.'),
    'funcoes': (
        'Aqui você pode: (1) perguntar sobre direitos trabalhistas, como férias, rescisão, horas extras ou FGTS, e '
        'receber uma explicação com a fonte de cada informação; (2) consultar o andamento de um processo da Justiça do '
        'Trabalho no botão "Consulta processual", com o número completo; (3) enviar uma sentença ou um acórdão em PDF '
        'ou foto, no botão "Anexar PDF ou foto", para ver o tipo do documento, o resultado e os pedidos. O app não '
        'calcula valores do seu caso e não diz o que você deve fazer: para isso, procure um advogado, a Defensoria '
        'Pública ou o sindicato.'),
    'quem': (
        'A Lexo.AI é mantida por uma pessoa responsável pelo projeto, que nasceu de um trabalho em equipe sobre '
        'inteligência artificial e Direito do Trabalho. O contato, inclusive para pedidos sobre seus dados, está na '
        'página "Ajuda e privacidade".'),
    'modelo': (
        'Eu sou um programa, não uma pessoa nem um advogado. Para escrever a explicação, a Lexo.AI usa um modelo de '
        'linguagem de código aberto (Qwen3), por meio de um provedor externo (Groq). Antes de escrever, o app busca o '
        'texto da lei e das decisões numa base própria, e o modelo só pode usar esse texto. Depois, regras fixas '
        'conferem cada frase: ela precisa ter fonte e não pode trazer número que não está na fonte.'),
    'fontes': (
        'As respostas vêm de três bases: a legislação (CLT, Constituição, Código Civil, CPC, a lei do trabalho '
        'doméstico e outras leis trabalhistas, já com a Emenda Constitucional 141/2026), decisões do TST, de TRTs e do '
        'STF, e as súmulas e orientações do TST. Cada resposta mostra no máximo 2 fontes, as mais relevantes, e cada '
        'frase precisa estar apoiada numa delas. Mesmo assim, a resposta pode simplificar uma regra ou deixar de fora '
        'uma exceção. Ela é informativa: para decidir sobre o seu caso, confirme com um advogado, a Defensoria Pública '
        'ou o sindicato.'),
    'advogado': (
        'Não. A Lexo.AI explica o que diz a lei de forma geral, mas não analisa o seu caso, não diz o que você deve '
        'fazer e não promete resultado. Para orientação sobre a sua situação, procure um advogado, a Defensoria '
        'Pública ou o sindicato da sua categoria.'),
    'dados': (
        'O texto das suas perguntas e das respostas não é guardado: o registro técnico tem só a data, um código que '
        'não permite recuperar a pergunta, as fontes usadas e o tempo, e é apagado depois de 90 dias. Seu IP fica só na '
        'memória, por até 1 hora, para o limite de perguntas. Antes de ir para o provedor do modelo de linguagem, a '
        'pergunta passa por uma troca de dados pessoais (CPF, e-mail, telefone, endereço, número de processo e outros); '
        'nomes de pessoas não são trocados, por isso não escreva nomes nem dados seus. O documento que você envia não '
        'é gravado em disco nem vai para nenhum provedor: é lido no próprio servidor e apagado. Os detalhes estão na '
        'página "Ajuda e privacidade".'),
    'documento': (
        'Você pode enviar uma sentença ou um acórdão trabalhista em PDF ou foto (JPG, PNG, WEBP ou TIFF), com até '
        '10 MB e 30 páginas, no botão "Anexar PDF ou foto". O app mostra o tipo do documento, o resultado e os pedidos, '
        'cada um com o trecho de onde saiu. Nenhum modelo de linguagem lê o documento, e ele não é guardado. Se a foto '
        'estiver desfocada, escura ou torta, o app diz o que corrigir.'),
    'processo': (
        'No botão "Consulta processual", informe o número completo do processo no padrão CNJ, com 20 dígitos '
        '(NNNNNNN-DD.AAAA.J.TR.OOOO). O app consulta o DataJud, a base pública do Conselho Nacional de Justiça, e mostra '
        'as movimentações e os dados do processo. Só funciona para processos da Justiça do Trabalho e com o número '
        'completo e correto: não há busca por nome ou CPF, e processos em sigilo não são mostrados.'),
    'custo': (
        'A Lexo.AI é gratuita e não pede cadastro. Há limites de uso para o serviço funcionar para todos: até 20 '
        'perguntas ou documentos por hora para cada pessoa.'),
    'limites': (
        'Não é preciso criar conta. Cada pessoa pode fazer até 20 perguntas ou envios de documento por hora, com '
        'um limite de uso do modelo de linguagem que dá cerca de 5 respostas completas por hora, e a pergunta pode ter '
        'até 1.500 caracteres. Uma resposta costuma levar menos de um minuto, e a leitura de um '
        'documento, alguns segundos. Em horários de muito uso, pode aparecer um aviso para tentar de novo depois.'),
}


def reconhecer(pergunta: str) -> bool:
    """A pergunta é sobre o app (e não sobre Direito do Trabalho)?"""
    base = g._sem_acento(pergunta or '')
    if _FORTE.search(base):
        return True
    return bool(_FRACO.search(base)) and not juridica(base)


def assunto(pergunta: str) -> str:
    base = g._sem_acento(pergunta or '')
    for nome, padrao in _ASSUNTOS:
        if padrao.search(base):
            return nome
    return 'geral'


def responder(pergunta: str) -> str:
    return f'{RESPOSTAS[assunto(pergunta)]} {_ENCERRAMENTO}'
