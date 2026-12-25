"""How risky one action on the user's desktop is (3.0, PLAN D4).

Every computer-use and browser action is put in one of five classes before it
runs. The class says how much Flow needs to know before it acts; the policy
(``policy.decide``) turns it, the grants and the chat's taint into allow, ask
or refuse.

- **R0 look:** list apps, read a window. Allowed; what is read taints the chat.
- **R1 act:** click, scroll, focus. Allowed with "Look and act", else asks.
- **R2 type:** typing text. Asks, showing the text, when the chat is tainted
  and the user did not write it.
- **R3 consequential:** Send, Submit, Delete, Pay, Install, Sign in, clicked or
  pressed with Enter or Space or by typing at them; Enter or Space where Flow
  does not know the focus and such a control is there; Enter in a messaging app;
  Alt+S and Delete in a mail app; bringing a window to the front. Always asks.
- **R4 never:** refused apps, password fields, system key chords. Refused.

A class only ever goes up: the checks below look for reasons to be more
careful, and nothing here makes an action less risky than its kind.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Literal

from .apps import AppIdentity
from .blocklist import verdict_for

RiskClass = Literal["look", "act", "type", "consequential", "never"]
#: The classes in order, R0 to R4.
RISK_ORDER: tuple[RiskClass, ...] = ("look", "act", "type", "consequential", "never")

ActionKind = Literal[
    "list_apps",
    "look",
    "click",
    "double_click",
    "right_click",
    "type",
    "key",
    "scroll",
    "focus",
    "open_app",
]

#: Why an action is in its class, as short tags the approval card shows.
BLOCKED_APP = "blocked_app"
PASSWORD_FIELD = "password_field"
SYSTEM_KEYS = "system_keys"
CONSEQUENTIAL_CONTROL = "consequential_control"
SENDS_MESSAGE = "sends_message"
FOREGROUND = "foreground"
TYPES_TEXT = "types_text"

#: Words on a button or menu item that mean the click does something that
#: cannot simply be undone, or that leaves the machine. In English, and the same few
#: in the languages Windows and websites are most used in here.
_CONSEQUENTIAL_WORDS = re.compile(
    r"\b(?:"
    r"send|submit|delete|remove|erase|discard|wipe|pay|buy|purchase|order|donate"
    r"|check[ -]?out|transfer|withdraw|deposit|install|uninstall|format|deploy"
    r"|sign[ -]?(?:in|up|out)|log[ -]?(?:in|on|out)|register|publish|post|repost"
    r"|share|confirm|accept|agree|approve|allow|authori[sz]e|grant|trust|enable"
    r"|(?:un)?subscribe|reply all|forward|merge|call|run|(?:open|run|install) anyway"
    r"|replace|overwrite|do(?:n'?t| not) save|reset|turn (?:off|on)|disable"
    r"|deactivate|block|unblock|shut ?down|restart|book now|reserve"
    r"|empty (?:the )?(?:recycle bin|trash|bin|folder|deleted items|junk|spam)"
    r"|clear (?:all|data|history)|leave (?:meeting|call|group|chat|server|team)"
    # German
    r"|(?:ab|ver)?senden|abschicken|löschen|entfernen|verwerfen|kaufen|(?:be)?zahlen"
    r"|bestellen|überweisen|(?:de)?installieren|anmelden|einloggen|registrieren"
    r"|veröffentlichen|teilen|bestätigen|akzeptieren|annehmen|zustimmen|genehmigen"
    r"|erlauben|zulassen|abonnieren|ersetzen|überschreiben|nicht speichern"
    r"|zurücksetzen|deaktivieren|ausschalten|weiterleiten|allen antworten"
    # French
    r"|envoyer|supprimer|effacer|acheter|payer|commander|transférer|(?:dés)?installer"
    r"|(?:se )?connecter|s'inscrire|publier|partager|confirmer|accepter|approuver"
    r"|autoriser|s'abonner|remplacer|ne pas enregistrer|réinitialiser|désactiver"
    r"|valider|soumettre|répondre à tous|vider"
    # Spanish and Portuguese
    r"|enviar|eliminar|borrar|excluir|apagar|quitar|remover|descartar|comprar|pagar"
    r"|(?:hacer|realizar) (?:el )?pedido|finalizar (?:compra|pedido)|transferir"
    r"|(?:des)?instalar|iniciar sesión|iniciar sessão|fazer login|entrar|registrarse"
    r"|publicar|compartir|compartilhar|partilhar|confirmar|aceptar|aceitar|aprobar"
    r"|aprovar|autorizar|permitir|suscribirse|assinar|reemplazar|substituir"
    r"|no guardar|não (?:guardar|salvar)|restablecer|redefinir|desactivar|desativar"
    r"|reenviar|encaminhar|responder a todos|vaciar|esvaziar"
    # Italian
    r"|invia|elimina|cancella|rimuovi|scarta|acquista|compra|paga|ordina|trasferisci"
    r"|(?:dis)?installa|accedi|registrati|pubblica|condividi|conferma|accetta|approva"
    r"|autorizza|consenti|iscriviti|abbonati|sostituisci|non salvare|reimposta"
    r"|ripristina|disattiva|inoltra|rispondi a tutti|svuota"
    # Dutch and Polish
    r"|verzenden|versturen|verwijderen|kopen|betalen|bestellen|installeren|inloggen"
    r"|aanmelden|publiceren|delen|bevestigen|accepteren|toestaan|vervangen"
    r"|niet opslaan|doorsturen|wyślij|usuń|kup|zapłać|zamów|zainstaluj|zaloguj"
    r"|opublikuj|udostępnij|potwierdź|akceptuj|zezwól|zastąp|nie zapisuj"
    r")\b"
    # Hindi and Tamil, whose signs are no word boundary to a pattern.
    r"|भेजें|हटाए|मिटाए|खरीदें|भुगतान|साइन इन|लॉग इन|साझा कर|शेयर कर|पुष्टि|स्वीकार"
    r"|अनुमति|इंस्टॉल|सबमिट|पोस्ट कर|सदस्यता|अनुप्रेषित"
    r"|அனுப்பு|நீக்கு|வாங்கு|செலுத்து|உள்நுழை|பகிர்|உறுதி|ஏற்கிறேன்|ஏற்றுக்கொள்|அனுமதி"
    r"|நிறுவு|மாற்றியமை|சமர்ப்பி|இடுகையிடு|குழுசேர்",
    re.IGNORECASE,
)
#: A plain yes says nothing of what it agrees to: the question is in the window, which
#: may ask whether to delete something. Only at the start: "Is this OK?" is no answer.
_YES = re.compile(
    r"(?:yes|ok|okay|ja|oui|sí|sì|sim|tak)(?:\b|$)|हाँ|हां|ठीक है|ஆம்|சரி", re.IGNORECASE
)

#: Apps where Enter sends what was typed.
_MESSAGING_APPS = (
    "outlook",
    "olk",
    "ms-teams",
    "teams",
    "slack",
    "discord",
    "whatsapp",
    "telegram",
    "signal",
    "thunderbird",
    "skype",
    "zoom",
    "beeper",
    "chatgpt",
    "ciscocollabhost",
    "claude",
    "copilot",
    "dingtalk",
    "discordcanary",
    "discordptb",
    "element*",
    "feishu",
    "ferdium",
    "franz",
    "google chat",
    "guilded",
    "instagram",
    "kakaotalk",
    "keybase",
    "lark",
    "line",
    "mattermost*",
    "messenger",
    "phoneexperiencehost",
    "qq",
    "rambox",
    "rocket.chat",
    "session",
    "signal-desktop",
    "teamspeak*",
    "threema",
    "trillian",
    "viber",
    "webex*",
    "wechat*",
    "weixin",
    "wire",
    "zalo",
    "zulip",
)
_MESSAGING_AUMIDS = (
    "MSTeams_",
    "Microsoft.OutlookForWindows_",
    "5319275A.WhatsAppDesktop_",
    "Facebook.",
    "Microsoft.SkypeApp_",
    "Microsoft.YourPhone_",
)
#: What a box is called in which Enter sends, in any other app or on a page.
_WRITES_TO_SOMEONE = re.compile(
    r"\b(?:message|repl(?:y|ies)|chat|comment|send a|write (?:a|to)|tweet|dm"
    r"|nachricht|antwort(?:en)?|kommentar|répondre|commentaire|mensaje"
    r"|responder|comentario|mensagem|comentário|messaggio|rispondi|commento|bericht"
    r"|wiadomość)\b|संदेश|जवाब|செய்தி|பதில்",
    re.IGNORECASE,
)
#: Mail apps, whose shortcuts send and delete with no button to judge.
_MAIL_APPS = ("outlook", "olk", "thunderbird")
_MAIL_AUMIDS = ("Microsoft.OutlookForWindows_",)

#: Key chords Flow never presses, alone or with more keys: they open a way around
#: every other rule. Any with the Windows key (Run, Start, Settings, the power menu),
#: the security screen, Start and Task Manager by other keys, and the ones that go to
#: another window, which nobody allowed Flow to use.
_SYSTEM_CHORDS = (
    frozenset({"win"}),
    frozenset({"ctrl", "alt", "delete"}),
    frozenset({"ctrl", "esc"}),
    frozenset({"alt", "tab"}),
    frozenset({"alt", "esc"}),
)
#: Flow's stop key unless the user chose another (settings/models.py). It is the
#: user's: pressed by the agent, it would stop whatever else Flow is doing.
DEFAULT_STOP_KEY = "Control+Alt+Shift+S"
_KEY_ALIASES = {
    "control": "ctrl",
    "ctl": "ctrl",
    "commandorcontrol": "ctrl",
    "lctrl": "ctrl",
    "rctrl": "ctrl",
    "lcontrol": "ctrl",
    "rcontrol": "ctrl",
    "lalt": "alt",
    "ralt": "alt",
    "lshift": "shift",
    "rshift": "shift",
    "windows": "win",
    "super": "win",
    "meta": "win",
    "cmd": "win",
    "command": "win",
    "winkey": "win",
    "winleft": "win",
    "winright": "win",
    "leftwin": "win",
    "rightwin": "win",
    "start": "win",
    "⌘": "win",
    "⊞": "win",
    "del": "delete",
    "escape": "esc",
    "return": "enter",
    "option": "alt",
    "lwin": "win",
    "rwin": "win",
    "spacebar": "space",
}
#: Keys that press the button they are sent to, as a click would.
_PRESSES = frozenset({"enter", "space"})
#: What is pressed and takes no text, so that text typed at it presses it.
_PRESSED_ROLES = re.compile(r"button|menu ?item|link|check ?box", re.IGNORECASE)
#: What Delete only takes a character out of.
_WRITTEN_ROLES = re.compile(r"edit|document|(text|search|combo) ?(box|field)", re.I)


@dataclass(frozen=True, slots=True)
class Target:
    """The element an action is aimed at, as the window's UI tree names it."""

    role: str = ""
    name: str = ""
    is_password: bool = False
    #: Not known to have the focus: the control it would matter to press that the
    #: window "has", or "had" when all of it was last seen. "" for a known target.
    guessed: Literal["", "has", "had"] = ""


@dataclass(frozen=True, slots=True)
class Action:
    """One action on the desktop, as the policy sees it."""

    kind: ActionKind
    app: AppIdentity | None = None
    target: Target | None = None
    text: str | None = None
    keys: str | None = None
    #: The window must come to the front for this action (no background input).
    foreground: bool = False


@dataclass(frozen=True, slots=True)
class Risk:
    level: RiskClass
    tags: tuple[str, ...] = field(default=())
    reason: str = ""


def key_chord(keys: str) -> frozenset[str]:
    """``"Ctrl+Alt+Del"`` -> ``{"ctrl", "alt", "delete"}``: keys compared as a set."""

    parts = (part.strip().lower() for part in re.split(r"[+\-\s]+", keys) if part)
    return frozenset(_KEY_ALIASES.get(part, part) for part in parts if part)


def typed_text(text: str, title: str = "Text to type") -> str:
    """What a step types, for the approval card, with every line of it set in: a
    text of several lines cannot pass for lines of the card's own."""

    # A line break at the end cannot be seen, and in a chat it sends the text.
    if text.endswith(("\n", "\r")):
        title += ", with Enter at the end"
    return "\n".join((f"{title}:", *(f"    {line}" for line in text.splitlines())))


def _says_something_final(name: str) -> bool:
    text = unicodedata.normalize("NFC", name).replace("\u2019", "'").strip()
    return bool(_CONSEQUENTIAL_WORDS.search(text) or _YES.match(text))


def is_consequential_control(role: str, name: str) -> bool:
    """Whether pressing this does something that cannot simply be undone."""

    return bool(_PRESSED_ROLES.search(role)) and _says_something_final(name)


def has_line_break(text: str) -> bool:
    """Whether typing this presses Enter somewhere in it."""

    return len(f"{text}.".splitlines()) > 1


def writes_to_someone(name: str) -> bool:
    """Whether a box of this name holds a message, which Enter would send."""

    return bool(_WRITES_TO_SOMEONE.search(unicodedata.normalize("NFC", name)))


def is_messaging(app: AppIdentity | None) -> bool:
    return app is not None and app.is_one_of(_MESSAGING_APPS, _MESSAGING_AUMIDS)


def _raise(current: Risk, level: RiskClass, tag: str, reason: str) -> Risk:
    """``current``, raised to ``level`` when that is higher, with ``tag`` added."""

    higher = RISK_ORDER.index(level) > RISK_ORDER.index(current.level)
    return Risk(
        level=level if higher else current.level,
        tags=(*current.tags, tag) if tag not in current.tags else current.tags,
        reason=reason if higher or not current.reason else current.reason,
    )


def _is_system_chord(keys: str, stop_key: str) -> bool:
    chord = key_chord(keys)
    return any(
        system <= chord
        for system in (
            *_SYSTEM_CHORDS,
            key_chord(DEFAULT_STOP_KEY),
            key_chord(stop_key),
        )
    )


def classify(
    action: Action,
    flow_pids: frozenset[int] = frozenset(),
    stop_key: str = DEFAULT_STOP_KEY,
) -> Risk:
    """The class of one action, and the tags that say why. ``stop_key`` is the one the
    user has set."""

    if action.kind in ("list_apps", "look"):
        risk = Risk("look")
    elif action.kind == "type":
        risk = Risk("type", (TYPES_TEXT,))
    else:
        risk = Risk("act")

    if action.app is not None:
        verdict = verdict_for(action.app, flow_pids)
        if verdict.level == "refuse":
            return _raise(risk, "never", BLOCKED_APP, verdict.reason)

    target = action.target
    if target is not None and target.is_password and action.kind in ("type", "key"):
        return _raise(
            risk,
            "never",
            PASSWORD_FIELD,
            "Flow never types into a password field. Take over to sign in yourself.",
        )
    if action.keys and _is_system_chord(action.keys, stop_key):
        return _raise(
            risk,
            "never",
            SYSTEM_KEYS,
            "Flow never presses this key combination: it opens a way around "
            "Flow's rules.",
        )

    presses = (
        action.kind in ("click", "double_click")
        or (
            action.kind == "key"
            and action.keys is not None
            and bool(_PRESSES & key_chord(action.keys))
        )
        or (
            action.kind == "type"
            and target is not None
            and _PRESSED_ROLES.search(target.role) is not None
        )
    )
    if target is not None and presses and _says_something_final(target.name):
        risk = _raise(
            risk,
            "consequential",
            CONSEQUENTIAL_CONTROL,
            f'"{target.name.strip()[:80]}" may do something that cannot be undone.'
            if not target.guessed
            else "Flow cannot tell what this key would press, and this window "
            f'{target.guessed} "{target.name.strip()[:80]}".',
        )
    if (action.keys is not None and "enter" in key_chord(action.keys)) or (
        # Anywhere in the text: each line break is an Enter, so everything before
        # the first one is sent.
        action.text is not None and has_line_break(action.text)
    ):
        if is_messaging(action.app):
            risk = _raise(
                risk,
                "consequential",
                SENDS_MESSAGE,
                "Enter sends the message in this app.",
            )
        elif (
            target is not None
            and _WRITTEN_ROLES.search(target.role)
            and writes_to_someone(target.name)
        ):
            risk = _raise(
                risk,
                "consequential",
                SENDS_MESSAGE,
                f'Enter in "{target.name.strip()[:80]}" may send what was typed.',
            )
    if (
        action.keys is not None
        and action.app is not None
        and action.app.is_one_of(_MAIL_APPS, _MAIL_AUMIDS)
    ):
        chord = key_chord(action.keys)
        if chord == {"alt", "s"}:
            risk = _raise(
                risk, "consequential", SENDS_MESSAGE, "Alt+S sends the message here."
            )
        if "delete" in chord and not (
            target is not None and _WRITTEN_ROLES.search(target.role)
        ):
            risk = _raise(
                risk,
                "consequential",
                CONSEQUENTIAL_CONTROL,
                "Delete removes the message that is selected.",
            )
    if action.foreground:
        risk = _raise(
            risk,
            "consequential",
            FOREGROUND,
            "This brings the window to the front, over what you are doing.",
        )
    return risk


__all__ = [
    "BLOCKED_APP",
    "CONSEQUENTIAL_CONTROL",
    "DEFAULT_STOP_KEY",
    "FOREGROUND",
    "PASSWORD_FIELD",
    "RISK_ORDER",
    "SENDS_MESSAGE",
    "SYSTEM_KEYS",
    "TYPES_TEXT",
    "Action",
    "ActionKind",
    "Risk",
    "RiskClass",
    "Target",
    "classify",
    "has_line_break",
    "is_consequential_control",
    "is_messaging",
    "key_chord",
    "typed_text",
    "writes_to_someone",
]
