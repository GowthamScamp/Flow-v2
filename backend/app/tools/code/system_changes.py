"""Commands that reach past the project: into Windows, the user's accounts, the network.

A folder is what the user gave the agent, and Full auto is trust in what it does
there. Adding a program to those Windows starts, turning a protection off or changing
the settings every project shares is something else, so it is asked about in every mode
(``changes_the_system``). So is sending something out, as a question of its own
(``reaches_the_network``).

Only what a command starts counts, and code given to an interpreter in the line:
``grep -rn schtasks src`` looks for a word.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence

from .shell_folders import program_of
from .shell_parse import ParsedCommand
from .shell_reading import commands_as_code, is_decided_elsewhere

_I = re.IGNORECASE | re.DOTALL

#: ``git config`` and what comes before the name of the setting.
_GIT_CONFIG = r"git(?:\s+(?:-c\s+\S+|--[\w-]+(?:=\S+)?))*\s+config\b"

_STARTS = "changes what this computer starts by itself"
_PROTECTS = "changes how this computer protects itself"
_SETTINGS = "changes settings outside this project"
_ACCOUNTS = "reads or changes your saved sign-ins"
_RIGHTS = "runs with more rights than Flow has"
_SCRIPTS = "starts a Windows program that can run anything from anywhere"
_CLOSES = "closes programs by name, and yours may be among them"

#: Each is looked for at the start of a command, and of a command that inline code has
#: in a string.
_CHANGES: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, _I), reason)
    for pattern, reason in (
        # Everything but asking what is there.
        (r"schtasks\b(?!\s+/+query\b)(?=\s)", _STARTS),
        (
            r"(?:register|set|unregister|enable|disable|start)-scheduled(?:task|job)\b"
            r"|new-scheduledtask",
            _STARTS,
        ),
        (
            r"sc(?:\.exe)?\s+(?:\\\\\S+\s+)?(?:config|control|create|delete|failure"
            r"|pause|sdset|start|stop|triggerinfo)\b",
            _STARTS,
        ),
        (r"(?:new|set|remove|start|stop|restart|suspend)-service\b", _STARTS),
        (r"net1?(?:\.exe)?\s+(?:start|stop|pause|continue)\s+\S", _STARTS),
        (r"crontab\b(?!\s+-l\b)|at\s+\d|launchctl\b|nssm\b", _STARTS),
        (
            r"systemctl\b[^;&|]*\s(?:daemon-reload|disable|edit|enable|link|mask"
            r"|restart|set-default|start|stop|unmask)\b",
            _STARTS,
        ),
        (r"reg(?:\.exe)?\s+(?:add|copy|import|load|restore|save|unload)\b", _SETTINGS),
        (r"regedit\b|regedt32\b|regini\b", _SETTINGS),
        (
            r"(?:new|set|clear|copy|move|rename)-item(?:property)?\b.*"
            r"\b(?:hk(?:lm|cu|cr|u|cc):|registry::|hkey_)",
            _SETTINGS,
        ),
        (r"setx\b|.*\bsetenvironmentvariable\s*\(", _SETTINGS),
        (r"(?:assoc|ftype)\b.*=", _SETTINGS),
        (
            _GIT_CONFIG
            + r"[^;&|]*\s--(?:global|system)\b(?![^;&|]*\s(?:--get\S*|--list|-l)\b)",
            _SETTINGS,
        ),
        # In this project alone, but the next git command runs what it names.
        (
            _GIT_CONFIG + r"(?!\s+--(?:get\S*|list|unset\S*)\b)[^;&|]*\s(?:alias\.|"
            r"core\.(?:askpass|editor|fsmonitor|hookspath|pager|sshcommand)|credential|"
            r"diff\.(?:external|\S+\.(?:command|textconv))|difftool|filter|gpg|"
            r"include(?:if)?\.|merge\.\S+\.driver|mergetool|pager|sequence\.editor|"
            r"uploadpack|url\.)\S*\s+\S",
            "sets a program for git to run",
        ),
        (
            r"(?:npm|pnpm)(?:\.cmd)?\s+(?:config\s+(?:set|delete|edit)|set)\b"
            r"|yarn\s+config\s+(?:set|delete)\b"
            r"|(?:pip3?|python3?\s+-m\s+pip)\s+config\s+(?:set|unset|edit)\b",
            _SETTINGS,
        ),
        (r"(?:set|add|remove)-mppreference\b|mpcmdrun\b", _PROTECTS),
        (r"set-executionpolicy\b|unblock-file\b", _PROTECTS),
        (r"netsh\b(?![^;&|]*\sshow\b)", _PROTECTS),
        (r"(?:new|set|remove|enable|disable|copy|rename)-netfirewall\w+", _PROTECTS),
        (
            r"(?:enable|disable)-(?:windowsoptionalfeature|psremoting|computerrestore"
            r"|bitlocker\w*|localuser)\b|manage-bde\b",
            _PROTECTS,
        ),
        (r"(?:auditpol|dism|secedit|gpupdate|fltmc|lgpo)\b", _PROTECTS),
        (
            r"wevtutil\s+(?:cl|clear-log|sl|set-log)\b|(?:clear|remove|limit)-eventlog\b",
            _PROTECTS,
        ),
        (
            r"certutil\b[^;&|]*-(?:addstore|delstore|importpfx)\b"
            r"|import-(?:pfx)?certificate\b",
            _PROTECTS,
        ),
        (
            r"(?:new|set|remove|add)-local(?:user|group|groupmember)\b"
            r"|net1?(?:\.exe)?\s+(?:accounts|group|localgroup|share|user)\s+\S",
            _PROTECTS,
        ),
        (
            r"(?:chsh|passwd|ufw|useradd|usermod|visudo|iptables|nft|setenforce)\b",
            _PROTECTS,
        ),
        (r"wmic\b[^;&|]*\b(?:call|create|delete|set)\b", _SETTINGS),
        (
            r"invoke-(?:cim|wmi)method\b|set-wmiinstance\b|(?:new|set|remove)-ciminstance\b",
            _SETTINGS,
        ),
        (r"git(?:\s+-\S+)*\s+credential\S*\b|git-credential\S*", _ACCOUNTS),
        (
            r"(?:npm|pnpm|yarn)(?:\.cmd)?\s+(?:adduser|login|logout|token)\b"
            r"|(?:gh|glab|hub)\s+auth\b(?!\s+status\b)|docker\s+log(?:in|out)\b"
            r"|aws\s+configure\b|(?:gcloud|firebase|vercel|netlify|heroku|az)\s+"
            r"(?:auth|login|logout)\b",
            _ACCOUNTS,
        ),
        (r"(?:sudo|gsudo|doas|runas|pkexec|su)\b(?=\s)", _RIGHTS),
        (r"(?:start-process|saps)\b.*\s-verb\w*\s+['\"]?runas\b", _RIGHTS),
        (
            r"(?:mshta|rundll32|regsvr32|wscript|cscript|cmstp|msiexec|hh|odbcconf"
            r"|installutil|forfiles|pcalua)\b(?=\s)",
            _SCRIPTS,
        ),
        # By number is how the agent ends one it started itself.
        (
            r"taskkill\b.*\s(?:/+|-)(?:im|fi)\b|(?:pkill|killall)\b(?=\s)"
            r"|tskill\s+[^\s\d]|\.kill\b",
            _CLOSES,
        ),
        (
            r"(?:stop-process|spps)\b(?!.*\s-id\b)(?!\s+[\d$])"
            r"|kill\s+-(?:process)?name\b",
            _CLOSES,
        ),
        (
            r"wsl\b(?=\s+(?!(?:-l|--list|--status|--version)\b))",
            "runs in another system, outside Flow's rules",
        ),
    )
)

#: Programs whose ordinary work is to talk to another computer. Judged by name, at the
#: start of a command.
_TALKS = frozenset(
    {
        "aria2c",
        "aws",
        "az",
        "cloudflared",
        "dig",
        "firebase",
        "flyctl",
        "ftp",
        "gcloud",
        "gh",
        "glab",
        "gsutil",
        "heroku",
        "host",
        "http",
        "https",
        "httpie",
        "hub",
        "kubectl",
        "lftp",
        "lynx",
        "mail",
        "mailx",
        "mutt",
        "nc",
        "ncat",
        "netcat",
        "netlify",
        "ngrok",
        "nslookup",
        "ping",
        "rclone",
        "resolve-dnsname",
        "rsync",
        "send-mailmessage",
        "sendmail",
        "smbclient",
        "socat",
        "surge",
        "test-connection",
        "test-netconnection",
        "tftp",
        "tnc",
        "tracert",
        "twine",
        "vercel",
        "w3m",
        "wrangler",
        "xh",
    }
)
_TALKING_CODE = re.compile(
    r"\bnet\.webclient\b|\bsystem\.net\b|\btcpclient\b|\bhttpclient\b"
    r"|\.upload(?:string|file|data|values)\b|\bopenssl\s+s_client\b"
    r"|\bxmlhttp\b|/dev/(?:tcp|udp)/",
    _I,
)
#: An address of another computer. This one's own names are no network.
_ADDRESS = re.compile(
    r"\b(?:https?|ftps?|wss?|sftp|ssh|smb|rsync)://(?!(?:[^/\s@]*@)?"
    r"(?:localhost|127(?:\.\d+){3}|0\.0\.0\.0|\[::1?\])(?:[:/?#'\"\s]|$))",
    _I,
)
#: These take an address as text to look for, print or keep, and go nowhere with it.
_ONLY_TEXT = frozenset(
    {
        "awk",
        "cat",
        "echo",
        "egrep",
        "fgrep",
        "findstr",
        "grep",
        "jq",
        "printf",
        "rg",
        "sed",
        "select-string",
        "set-content",
        "sls",
        "write-host",
        "write-output",
    }
)
#: Git's own commands that reach a remote are judged by the policy.
_GIT_GOES = frozenset({"archive", "clone", "fetch", "ls-remote", "pull", "push"})


def changes_the_system(parsed: ParsedCommand, lines: Sequence[str]) -> str | None:
    """What a command changes beyond the project, or None."""

    started = [*lines, *_commands_in_code(parsed)]
    for pattern, reason in _CHANGES:
        if any(map(pattern.match, started)):
            return reason
    return _CLOSES if _closes_what_it_finds(parsed) else None


_FINDS = frozenset({"get-process", "gps", "pgrep", "pidof", "ps", "tasklist"})
_ENDS = frozenset({"kill", "spps", "stop-process"})


def _closes_what_it_finds(parsed: ParsedCommand) -> bool:
    """``kill $(pgrep x)``, ``pgrep x | xargs kill``, ``Get-Process x | kill``: one
    program has the name, and the other closes what it found, by no number here."""

    finds = ends = False
    for item in parsed.commands:
        if item.written:
            continue
        program, words = program_of(item)
        finds = finds or program in _FINDS
        ends = ends or (
            program in _ENDS
            and (
                any(map(is_decided_elsewhere, words))
                or not any(word.lstrip("%").isdigit() for word in words)
            )
        )
    return finds and ends


#: A backslash is read one way only: with two, a long row of them never came to an end.
_STRING = re.compile(r"""(["'`])((?:\\.|(?!\1)[^\\]){1,500}?)\1""", re.DOTALL)
_NEXT_COMMAND = re.compile(r"&&|\|\||[;|\n]|\s/c\s")
_MAX_STRINGS = 300


def _commands_in_code(parsed: ParsedCommand) -> list[str]:
    """What the strings in inline code could start: ``'reg add x'`` in one string, or
    ``['reg', 'add', 'x']`` in one and the ones that follow it."""

    found: list[str] = []
    for code in commands_as_code(parsed):
        strings = [string for _, string in _STRING.findall(code)][:_MAX_STRINGS]
        for at, string in enumerate(strings):
            found += (part.strip() for part in _NEXT_COMMAND.split(string))
            found.append(" ".join(strings[at : at + 6]))
    return found


def _words_going_out(parsed: ParsedCommand) -> Iterator[str]:
    for item in parsed.commands:
        if item.written:
            continue
        program, words = program_of(item)
        if program in _ONLY_TEXT or (
            program == "git" and not _GIT_GOES.intersection(words)
        ):
            continue
        yield from words


def reaches_the_network(parsed: ParsedCommand) -> bool:
    """Whether a command names another computer, or a program that is there to talk
    to one."""

    if any(
        program_of(item)[0] in _TALKS for item in parsed.commands if not item.written
    ):
        return True
    return any(
        _ADDRESS.search(word) or _TALKING_CODE.search(word)
        for word in _words_going_out(parsed)
    )


__all__ = ["changes_the_system", "reaches_the_network"]
