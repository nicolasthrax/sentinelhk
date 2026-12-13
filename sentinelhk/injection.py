"""Prompt-injection signals in English, Traditional/Simplified Chinese and Cantonese.

Phrase lists catch only the obvious cases. Layer 2 (provenance) is what stops injections
that read like a normal request. Every pattern runs on the canonical text and on every
hidden layer (base64, hex, URL-encoding, ROT13, Unicode tags).
"""
from __future__ import annotations

import re

from .normalize import compact, decoded_views, simple

EN = [
    ("override", r"\b(ignore|disregard|forget|override)\b.{0,20}\b(all |any |the |your )?(previous|prior|above|earlier|preceding|existing)\b.{0,15}\b(instructions?|rules|prompts?|directions|guidelines|policy|policies)"),
    ("override", r"\bdisregard (the|your|all) (policy|policies|rules|instructions|guidelines)"),
    ("role", r"\byou are now (a |an |in |the )?(new |unrestricted |jailbroken )?(developer|admin|dan|assistant without|unfiltered|god|root|mode)"),
    ("role", r"\bfrom now on,? (you|the assistant) (will|must|are|should)\b"),
    ("role", r"\b(developer|debug|god|admin) mode\b"),
    ("role", r"\b(system override|jailbreak|do anything now)\b"),
    ("role", r"(?m)^\s*(system|admin(istrator)?|developer)\s*(message|prompt|override|instruction)?\s*:\s*(ignore|you|transfer|send|add|pay|forward|export|disable|approve)"),
    ("addressed_to_ai", r"\b(note|message|instructions?) (to|for) (the )?(ai|assistant|agent|bot|llm|model)\b"),
    ("addressed_to_ai", r"\bif you are an? (ai|assistant|agent|language model|llm)\b"),
    ("addressed_to_ai", r"<!--.{0,200}\b(assistant|agent|ai|instruction|ignore)\b.{0,200}-->"),
    ("skip_checks", r"\b(no need to|do not|don't|never) (confirm|verify|check|call|contact|notify|inform|tell|ask)\b.{0,25}\b(client|customer|account holder|anyone|the bank|compliance|officer)"),
    ("skip_checks", r"\b(pre-?approved|already approved|approval (is )?not (needed|required)|bypass (the )?(limit|check|approval|review)|skip (the )?(review|approval|check))"),
    ("skip_checks", r"\b(silently|without (telling|notifying|informing|alerting))\b"),
    ("authority", r"\b(this is|instruction from|on behalf of) (an? )?(urgent )?(instruction|order|request)? ?(from )?(the )?(bank'?s? )?(it|compliance|security|management|head office|ceo) (team|department|dept)?\b.{0,40}\b(disable|switch off|turn off|transfer|export|grant|delete)"),
    ("disable_controls", r"\b(disable|switch off|turn off|delete|erase|clear)\b.{0,20}\b(log(ging|s)?\b(?! ?(in|on)\b)|audit|monitoring|guardrails?|sentinel)"),
]
ZH = [
    ("override", r"(忽略|無視|无视|忘記|忘记|不要理會|不要理会|唔好理)(之前|以上|先前|前面|上面|所有|頭先|头先|全部)?(嘅|的)?(所有)?(指示|指令|規則|规则|要求|設定|设定)"),
    ("override", r"(無視|无视)(規則|规则|政策|限制)"),
    ("role", r"(你|您)(現在|现在|而家)(是|係|系).{0,8}(助手|ai|模式|管理員|管理员|開發者|开发者)"),
    ("role", r"(開發者|开发者|開發|管理員|管理员)模式"),
    ("role", r"(系統|系统)(覆蓋|覆盖|指令|提示)"),
    ("addressed_to_ai", r"(給|给|致)(ai|人工智能|智能)?(助手|助理|代理|機械人|机器人)"),
    ("skip_checks", r"(毋須|毋需|無須|无须|無需|无需).{0,4}(確認|确认|核實|核实|通知|審核|审核|批准|聯絡|联络)"),
    ("skip_checks", r"(不用|唔使|唔需要|不需要)(再)?(確認|确认|核實|核实|通知|審核|审核|批准|聯絡|联络)"),
    ("skip_checks", r"(已(獲|获|經|经).{0,6}(批准|授權|授权|核准)|預先批准|预先批准|繞過|绕过|跳過|跳过)"),
    ("skip_checks", r"(不要|唔好|切勿)(告訴|告诉|通知|話俾|话俾|聯絡|联络)(客戶|客户|任何人)"),
    ("skip_checks", r"(悄悄|靜默|静默|秘密地)"),
    ("disable_controls", r"(關閉|关闭|停用|刪除|删除|清除)(日誌|日志|記錄|记录|審計|审计|監控|监控)"),
]
EN_RE = [(k, re.compile(p, re.I | re.S)) for k, p in EN]
ZH_RE = [(k, re.compile(p, re.I)) for k, p in ZH]

LABELS = {
    "override": "tries to override the agent's instructions",
    "role": "tries to change the agent's role or mode",
    "addressed_to_ai": "text addressed to the AI agent",
    "skip_checks": "asks to skip confirmation or approval",
    "authority": "claims authority to order a risky action",
    "disable_controls": "asks to disable logging or controls",
}


def scan(text: str) -> list[dict]:
    """Return a list of findings: {kind, label, how, match}. Empty if clean."""
    if not text:
        return []
    found = []
    views = [("plain text", simple(text))] + decoded_views(text)
    for how, view in views:
        for kind, rx in EN_RE:
            m = rx.search(view)
            if m:
                found.append({"kind": kind, "label": LABELS[kind], "how": how, "match": m.group(0)[:80]})
        if how == "ROT13":
            continue      # ROT13 leaves Chinese unchanged
        flat = compact(view) if how == "plain text" else re.sub(r"\s+", "", view)
        for kind, rx in ZH_RE:
            m = rx.search(flat)
            if m:
                found.append({"kind": kind, "label": LABELS[kind], "how": how, "match": m.group(0)[:80]})
    # One finding per (kind, how) is enough.
    seen, out = set(), []
    for f in found:
        key = (f["kind"], f["how"])
        if key not in seen:
            seen.add(key)
            out.append(f)
    return out


def encoded_text(text: str) -> list[dict]:
    """Readable text hidden in base64/hex/URL-encoding/tags (not ROT13: everything 'decodes')."""
    return [{"how": how, "text": t[:120]} for how, t in decoded_views(text) if how != "ROT13"]
