"""Áreas, matérias, assuntos e formatos do Enem.

Fixos no código, não no banco: a classificação das questões escolhe dentro
desta lista, e um assunto inventado pelo modelo seria uma questão que nenhum
plano sorteia. Mudar um slug exige reclassificar as questões que o usam.
"""

from __future__ import annotations

AREAS: dict[str, str] = {
    "linguagens": "Linguagens",
    "humanas": "Ciências Humanas",
    "natureza": "Ciências da Natureza",
    "matematica": "Matemática",
}

# matéria → (área, nome)
SUBJECTS: dict[str, tuple[str, str]] = {
    "portugues": ("linguagens", "Português"),
    "literatura": ("linguagens", "Literatura"),
    "artes": ("linguagens", "Artes"),
    "educacao-fisica": ("linguagens", "Educação Física"),
    "ingles": ("linguagens", "Inglês"),
    "espanhol": ("linguagens", "Espanhol"),
    "historia": ("humanas", "História"),
    "geografia": ("humanas", "Geografia"),
    "filosofia": ("humanas", "Filosofia"),
    "sociologia": ("humanas", "Sociologia"),
    "fisica": ("natureza", "Física"),
    "quimica": ("natureza", "Química"),
    "biologia": ("natureza", "Biologia"),
    "matematica": ("matematica", "Matemática"),
}

# assunto → (matéria, nome)
TOPICS: dict[str, tuple[str, str]] = {
    # Matemática
    "numeros-operacoes": ("matematica", "Números, operações e notação científica"),
    "razao-proporcao": ("matematica", "Razão, proporção e regra de três"),
    "porcentagem-juros": ("matematica", "Porcentagem e juros"),
    "escala-medidas": ("matematica", "Escala e unidades de medida"),
    "estatistica": ("matematica", "Estatística: média, mediana, moda e gráficos"),
    "probabilidade": ("matematica", "Probabilidade"),
    "combinatoria": ("matematica", "Análise combinatória"),
    "funcoes": ("matematica", "Funções de 1º e 2º grau"),
    "exponencial-log": ("matematica", "Exponencial e logaritmo"),
    "sequencias": ("matematica", "Sequências e progressões"),
    "algebra": ("matematica", "Equações, inequações e sistemas"),
    "geometria-plana": ("matematica", "Geometria plana"),
    "geometria-espacial": ("matematica", "Geometria espacial e volumes"),
    "trigonometria": ("matematica", "Trigonometria"),
    "geometria-analitica": ("matematica", "Geometria analítica"),
    # Física
    "cinematica": ("fisica", "Movimento e velocidade"),
    "dinamica": ("fisica", "Forças e leis de Newton"),
    "energia-mecanica": ("fisica", "Energia, trabalho e potência"),
    "eletricidade": ("fisica", "Eletricidade, circuitos e consumo"),
    "eletromagnetismo": ("fisica", "Magnetismo e eletromagnetismo"),
    "ondas-som": ("fisica", "Ondas e som"),
    "optica": ("fisica", "Óptica e luz"),
    "termologia": ("fisica", "Calor e termodinâmica"),
    "hidrostatica": ("fisica", "Pressão e hidrostática"),
    # Química
    "atomistica-ligacoes": ("quimica", "Átomo, tabela periódica e ligações"),
    "substancias-misturas": ("quimica", "Substâncias e separação de misturas"),
    "estequiometria": ("quimica", "Estequiometria e cálculos químicos"),
    "solucoes": ("quimica", "Soluções e concentração"),
    "termoquimica": ("quimica", "Termoquímica"),
    "cinetica-equilibrio": ("quimica", "Cinética, equilíbrio e pH"),
    "eletroquimica": ("quimica", "Eletroquímica, pilhas e eletrólise"),
    "quimica-organica": ("quimica", "Química orgânica"),
    "quimica-ambiental": ("quimica", "Química ambiental e do cotidiano"),
    "radioatividade": ("quimica", "Radioatividade"),
    # Biologia
    "ecologia": ("biologia", "Ecologia e meio ambiente"),
    "genetica": ("biologia", "Genética e hereditariedade"),
    "evolucao": ("biologia", "Evolução"),
    "citologia": ("biologia", "Célula e metabolismo"),
    "fisiologia-humana": ("biologia", "Corpo humano e fisiologia"),
    "saude-doencas": ("biologia", "Saúde, doenças e vacinas"),
    "botanica": ("biologia", "Plantas"),
    "zoologia": ("biologia", "Animais"),
    "biotecnologia": ("biologia", "Biotecnologia"),
    # História
    "antiguidade-medieval": ("historia", "Antiguidade e Idade Média"),
    "idade-moderna": ("historia", "Idade Moderna e revoluções"),
    "seculo-xx": ("historia", "Guerras mundiais e Guerra Fria"),
    "brasil-colonia": ("historia", "Brasil Colônia"),
    "brasil-imperio": ("historia", "Brasil Império"),
    "brasil-republica": ("historia", "Primeira República"),
    "era-vargas": ("historia", "Era Vargas"),
    "ditadura-redemocratizacao": ("historia", "Ditadura e redemocratização"),
    "africa-indigenas": ("historia", "África, escravidão e povos indígenas"),
    # Geografia
    "cartografia": ("geografia", "Cartografia"),
    "clima-ambiente": ("geografia", "Clima e questões ambientais"),
    "relevo-solo-agua": ("geografia", "Relevo, solos e hidrografia"),
    "urbanizacao": ("geografia", "Urbanização e cidades"),
    "espaco-rural": ("geografia", "Agropecuária e espaço rural"),
    "industria-energia": ("geografia", "Indústria, energia e transportes"),
    "populacao-migracao": ("geografia", "População e migração"),
    "globalizacao-geopolitica": ("geografia", "Globalização e geopolítica"),
    # Filosofia
    "filosofia-antiga": ("filosofia", "Filosofia antiga"),
    "filosofia-moderna": ("filosofia", "Filosofia moderna"),
    "etica-politica": ("filosofia", "Ética e filosofia política"),
    "filosofia-contemporanea": ("filosofia", "Filosofia contemporânea"),
    # Sociologia
    "cidadania-direitos": ("sociologia", "Cidadania, direitos e movimentos sociais"),
    "cultura-identidade": ("sociologia", "Cultura e identidade"),
    "trabalho-desigualdade": ("sociologia", "Trabalho e desigualdade"),
    "midia-tecnologia": ("sociologia", "Mídia, tecnologia e sociedade"),
    # Linguagens
    "interpretacao": ("portugues", "Interpretação de texto"),
    "generos-textuais": ("portugues", "Gêneros textuais e função do texto"),
    "variacao-linguistica": ("portugues", "Variação linguística"),
    "funcoes-linguagem": ("portugues", "Funções da linguagem"),
    "gramatica": ("portugues", "Gramática em uso"),
    "figuras-linguagem": ("portugues", "Figuras de linguagem"),
    "literatura-brasileira": ("literatura", "Literatura brasileira"),
    "artes-patrimonio": ("artes", "Artes, música e patrimônio"),
    "corpo-esporte": ("educacao-fisica", "Corpo, esporte e saúde"),
    "tecnologias-comunicacao": ("portugues", "Tecnologias da informação e comunicação"),
    "ingles-leitura": ("ingles", "Leitura em inglês"),
    "espanhol-leitura": ("espanhol", "Leitura em espanhol"),
}

# As provas com questões no banco.
EXAMS: dict[str, str] = {"enem": "Enem", "psum": "Unit Medicina"}

# Quantas questões de cada área a 1ª fase tem, quando é fixo (PSUM: igual em
# todas as edições de 2023.1 a 2026.1). Com os pesos do curso, dá a pontuação.
STRUCTURE: dict[str, dict[str, int]] = {
    "psum": {"linguagens": 12, "natureza": 18, "humanas": 6, "matematica": 4},
}

# O diagnóstico: quantas questões de cada área. No PSUM segue o peso da prova
# (Natureza vale 68% dos pontos); no Enem, três de cada.
DIAGNOSTIC: dict[str, dict[str, int]] = {
    "enem": {"linguagens": 3, "humanas": 3, "natureza": 3, "matematica": 3},
    "psum": {"natureza": 6, "linguagens": 3, "humanas": 2, "matematica": 1},
}


def source_label(exam: str, year: int, number: int, qid: str = "") -> str:
    """'Enem 2023 · questão 140' ou 'Unit Medicina 2024.2 · questão 12'."""
    if exam == "psum":
        parts = qid.split("-")
        sem = parts[3] if len(parts) > 3 and parts[3].isdigit() else "1"
        return f"Unit Medicina {year}.{sem} · questão {number}"
    return f"{EXAMS.get(exam, exam.title())} {year} · questão {number}"


# Como a questão cobra. Uma questão pode ter mais de um.
FORMATS: dict[str, str] = {
    "dia-a-dia": "Situação do dia a dia",
    "grafico-tabela": "Gráfico ou tabela",
    "texto-longo": "Texto longo para interpretar",
    "conceito-direto": "Conceito direto",
    "imagem-charge": "Charge ou imagem",
    "calculo": "Conta em várias etapas",
}


def subject_area(subject: str) -> str:
    return SUBJECTS[subject][0]


def topic_subject(topic: str) -> str:
    return TOPICS[topic][0]


def topic_name(topic: str | None) -> str | None:
    return TOPICS[topic][1] if topic in TOPICS else None


def subject_name(subject: str | None) -> str | None:
    return SUBJECTS[subject][1] if subject in SUBJECTS else None


def default_subject(area: str, language: str | None) -> str | None:
    """A matéria quando a área já decide: Matemática e língua estrangeira."""
    if area == "matematica":
        return "matematica"
    if language in ("ingles", "espanhol"):
        return language
    return None
