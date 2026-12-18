"""
Natural replies to messages that are not questions about the documents:
greetings, thanks, "how are you", "who are you", "what can you do", goodbyes.

Why this exists: without it, EVERY message — even "hi" — goes through the
document search and the model, which can only answer "not found in the
documents". That is technically consistent and practically robotic.

Design choices:
- Rule-based, not model-based: instant, free, works even if Ollama is down,
  and a small local model can't be trusted to tell "hi" from a question
  reliably. It also can't wander off-topic or invent anything.
- Deliberately conservative: a message counts as small talk only if it is
  ENTIRELY small talk. "bonjour, combien de jours de télétravail ?" is a
  real question and goes to the document search (the greeting is harmless
  there). When in doubt, it's a question — a missed greeting costs one
  slightly stiff reply; a swallowed real question costs a wrong answer.
- French first (this is a Tunisian company), English too, plus the common
  Tunisian/Arabic greetings written in Latin letters.
"""
from __future__ import annotations

import re
import unicodedata


def normalize(text: str) -> str:
    """Lowercase, strip accents, turn punctuation into spaces, squeeze runs
    of 3+ identical letters ("heyyyy" -> "hey"). Arabic letters survive."""
    t = unicodedata.normalize("NFKD", text.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"(.)\1{2,}", r"\1", t)
    t = re.sub(r"[\W_]+", " ", t, flags=re.UNICODE)
    return re.sub(r"\s+", " ", t).strip()


def _alt(phrases: list[str]) -> str:
    """Regex alternation of normalized phrases, longest first so that
    "good morning" wins over "good"."""
    norm = sorted({normalize(p) for p in phrases}, key=len, reverse=True)
    return "(?:" + "|".join(re.escape(p) for p in norm) + ")"


_ADDRESS = _alt([
    "a tous", "tout le monde", "everyone", "everybody", "docassist", "doc assist", "assistant",
    "bot", "mon ami", "frere", "ami", "monsieur", "madame", "svp", "s il vous plait", "s il te plait",
    "please", "team", "l equipe",
])

_GREETINGS = _alt([
    "bonjour", "bonsoir", "salut", "coucou", "cc", "slt", "bjr", "bsr", "hello", "hi", "hey", "hiya",
    "yo", "good morning", "good afternoon", "good evening", "salam", "salem", "aslema", "3aslema",
    "aslama", "ahla", "ahlan", "ahla bik", "ahla bikom", "marhba", "marhaba", "salam alaykom",
    "salam alikoum", "assalamu alaykum", "assalam alaykom", "sbah el kheir", "sbah elkhir",
    "msa el kheir", "مرحبا", "اهلا", "أهلا", "سلام", "السلام عليكم", "صباح الخير", "مساء الخير",
])

_GREETING_PREFIX = re.compile(rf"^{_GREETINGS}(?: {_ADDRESS})*(?: |$)")

_ACK_WORDS = _alt([
    "ok", "okay", "oki", "d accord", "daccord", "dac", "super", "parfait", "cool", "top", "genial",
    "nickel", "tres bien", "bien", "compris", "c est compris", "ca marche", "c est bon", "entendu",
    "nice", "great", "got it", "alright", "waw", "wow",
])

_INTENT_PATTERNS: list[tuple[str, str]] = [
    ("how_are_you", _alt([
        "ca va", "ca va bien", "comment ca va", "comment vas tu", "comment allez vous", "comment tu vas",
        "comment va", "tu vas bien", "vous allez bien", "ca roule", "la forme", "how are you",
        "how are you doing", "how s it going", "how is it going", "what s up", "whats up", "sup",
        "labes", "labas", "chbik", "chnia ahwelek", "ahwelek", "kifech halek", "kifeh halek",
        "kif halek", "kifek",
    ]) + r"(?: bien| toi| et toi| et vous| aujourd hui| mon ami| today)*"),
    ("thanks", rf"(?:{_ACK_WORDS} )?" + _alt([
        "merci", "mercie", "merci a vous", "je vous remercie", "je te remercie", "shukran", "chokran",
        "barak allah fik", "barakallah fik", "thanks", "thank you", "thx", "thank you so much", "many thanks",
    ]) + r"(?:i)*(?: beaucoup| bcp| infiniment| a vous| a toi| bien| mille fois| pour (?:votre|ton|ta) aide"
        r"| pour tout| pour la reponse| so much| a lot| for your help)*"),
    ("goodbye", _alt([
        "au revoir", "aurevoir", "bye", "bye bye", "goodbye", "a bientot", "a plus", "a plus tard",
        "a demain", "a la prochaine", "ciao", "bonne soiree", "bonne journee", "bonne nuit",
        "bonne continuation", "bon week end", "see you", "see you later", "good night",
        "have a nice day", "beslema", "besslema", "bsaha",
    ])),
    ("identity", _alt([
        "qui es tu", "tu es qui", "t es qui", "qui est tu", "qui etes vous", "vous etes qui", "tu es quoi",
        "c est quoi ton nom", "c quoi ton nom", "quel est ton nom", "comment tu t appelles",
        "comment t appelles tu", "comment vous appelez vous", "tu t appelles comment", "ton nom",
        "presente toi", "presentez vous", "es tu un robot", "tu es un robot", "t es un robot",
        "tu es une ia", "es tu une ia", "who are you", "what are you", "what is your name",
        "what s your name", "your name", "introduce yourself", "are you a bot", "are you a robot",
        "are you an ai", "enta chkoun", "enti chkoun", "chkoun enti", "ismek", "chnowa ismek",
    ])),
    ("capabilities", _alt([
        "que peux tu faire", "que sais tu faire", "qu est ce que tu peux faire", "qu est ce que tu sais faire",
        "que peux tu faire pour moi", "tu peux faire quoi", "tu sais faire quoi", "que fais tu",
        "que fais tu exactement", "a quoi tu sers", "a quoi sers tu", "tu sers a quoi", "a quoi ca sert",
        "aide", "aide moi", "besoin d aide", "j ai besoin d aide", "help", "help me", "i need help",
        "what can you do", "how can you help", "how can you help me", "what do you do", "comment ca marche",
        "comment tu marches", "comment fonctionnes tu", "comment utiliser", "comment t utiliser",
        "peux tu m aider", "tu peux m aider", "pouvez vous m aider", "vous pouvez m aider",
        "can you help me", "can you help", "que puis je te demander", "que puis je vous demander",
        "je peux te demander quoi", "je peux te poser quoi", "sur quoi puis je te poser des questions",
        "quoi demander", "menu",
    ])),
    ("ack", _ACK_WORDS),
]
_COMPILED = [(name, re.compile(rf"^{pat}(?: {_ADDRESS})*$")) for name, pat in _INTENT_PATTERNS]

# Only short messages can be pure small talk; also keeps the regexes cheap.
_MAX_CHARS = 60
_MAX_WORDS = 9

_EN_MARKERS = re.compile(
    r"\b(hello|hi|hey|hiya|thanks?|thank|you|your|how|what|who|help|bye|goodbye|good|see|sup|nice|great|"
    r"got|alright|okay|can|are|introduce|yourself|name)\b"
)
_FR_MARKERS = re.compile(r"\b(bonjour|bonsoir|salut|merci|ca|qui|tu|vous|comment|aide|revoir|bientot|que|quoi)\b")


def classify(message: str) -> tuple[str, str] | None:
    """(intent, normalized_text) if the WHOLE message is small talk, else
    None. A greeting followed by anything that isn't itself small talk is
    NOT small talk."""
    text = normalize(message)
    if not text or len(message) > _MAX_CHARS or len(text.split()) > _MAX_WORDS:
        return None

    rest = text
    had_greeting = False
    while True:
        m = _GREETING_PREFIX.match(rest)
        if not m:
            break
        had_greeting = True
        rest = rest[m.end():].strip()
    if had_greeting and not rest:
        return "greeting", text
    if not rest:
        return None

    for name, pattern in _COMPILED:
        if pattern.match(rest):
            return name, text
    return None


def _is_english(text: str) -> bool:
    return bool(_EN_MARKERS.search(text)) and not _FR_MARKERS.search(text)


def _salutation(text: str, english: bool) -> str:
    first = text.split()[0] if text else ""
    if english:
        if text.startswith("good morning"):
            return "Good morning!"
        if text.startswith("good evening"):
            return "Good evening!"
        return "Hello!"
    if first == "bonsoir" or first == "bsr":
        return "Bonsoir !"
    if first in ("salut", "coucou", "cc", "slt"):
        return "Salut !"
    if first in ("salam", "salem", "aslema", "3aslema", "aslama", "ahla", "ahlan", "marhba", "marhaba", "sbah", "msa"):
        return "Ahlan !"
    return "Bonjour !"


def _docs_hint(doc_count: int, english: bool) -> str:
    if english:
        if doc_count <= 0:
            return "No document is indexed yet: add some from the Library tab."
        return f"{doc_count} document{'s are' if doc_count > 1 else ' is'} currently indexed."
    if doc_count <= 0:
        return "Aucun document n'est encore indexé : ajoutez-en depuis l'onglet Bibliothèque."
    return f"{doc_count} document{'s sont' if doc_count > 1 else ' est'} actuellement indexé{'s' if doc_count > 1 else ''}."


_FR = {
    "greeting": "{salut} Je suis DocAssist, l'assistant documentaire de MTDS. Posez-moi une question sur la documentation, je vous réponds avec les sources. {docs}",
    "how_are_you": "Ça va très bien, merci ! Et vous ? Quelle question puis-je chercher pour vous dans la documentation ? {docs}",
    "thanks": "Avec plaisir ! N'hésitez pas si vous avez une autre question sur la documentation.",
    "goodbye": "À bientôt ! Je reste disponible dès que vous aurez une autre question.",
    "identity": "Je suis DocAssist, un assistant documentaire interne développé pour MTDS. Je fonctionne entièrement en local (aucune donnée ne quitte l'ordinateur) et je réponds uniquement à partir des documents indexés, en citant mes sources. {docs}",
    "capabilities": "Je peux répondre à vos questions à partir des documents indexés (procédures, notices, politiques internes…), en citant le document et la page. Posez une question directement, puis des questions de relance comme « et pour les stagiaires ? ». Si l'information n'est pas dans les documents, je vous le dis au lieu de l'inventer. {docs}",
    "ack": "Très bien ! Posez-moi votre question quand vous voulez.",
}
_EN = {
    "greeting": "{salut} I'm DocAssist, MTDS's internal documentation assistant. Ask me a question about the documentation and I'll answer with sources. {docs}",
    "how_are_you": "I'm doing great, thanks! And you? What can I look up for you in the documentation? {docs}",
    "thanks": "You're welcome! Let me know if you have another question about the documentation.",
    "goodbye": "See you soon! I'm here whenever you have another question.",
    "identity": "I'm DocAssist, an internal documentation assistant built for MTDS. I run entirely on this computer (no data leaves it) and answer only from the indexed documents, citing my sources. {docs}",
    "capabilities": "I can answer your questions from the indexed documents (procedures, manuals, internal policies…), citing the document and page. Ask a question directly, then follow-ups like « what about interns? ». If the information isn't in the documents, I'll say so instead of making it up. {docs}",
    "ack": "Great! Ask me your question whenever you like.",
}


def reply(message: str, doc_count: int = 0) -> str | None:
    """The small-talk reply for `message`, or None if it is a real question
    (which then goes through the normal document search)."""
    found = classify(message)
    if found is None:
        return None
    intent, text = found
    english = _is_english(text)
    template = (_EN if english else _FR)[intent]
    return template.format(salut=_salutation(text, english), docs=_docs_hint(doc_count, english)).strip()
