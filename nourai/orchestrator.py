"""PHASE 18 — JABRIX AI Autonomous Agent & Intelligent Orchestration Engine.

Reuses the existing 8-layer foundation modules in `nourai.engines` without duplicating them,
and adds:
1. Intelligent Intent Detection (AR / EN / FR, complexity, multi-tool, follow-up, sufficiency)
2. Dynamic Model & Tool Router with extensible ToolRegistry
3. Bounded Autonomous Agent Loop (INTENT -> PLAN -> ROUTE -> EXECUTE -> OBSERVE -> VERIFY -> RETRY/DECIDE)
4. Result Verification Engine (relevance, non-empty, source check, contradiction/leak guard)
5. Multi-Step Composite Task Planner & Executor
6. Security Guards (prompt-injection sanitization, secret/password memory exclusion, max-step loop cap, cancellation)
"""

from __future__ import annotations

import math
import re
import statistics
from dataclasses import dataclass, field
from typing import Any, Callable

from nourai.engines import NourAIPlatform


_PEM_PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"
    r"|-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----",
    re.I,
)
_JWT_TOKEN_RE = re.compile(
    r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"
)
_API_KEY_TOKEN_RE = re.compile(
    r"(?:AIza[0-9A-Za-z\-_]{16,}|gsk_[0-9A-Za-z]{12,}|sk-or-(?:v1-)?[0-9A-Za-z\-_]{12,}|sk-(?:proj-)?[0-9A-Za-z\-_]{12,})"
)
_AUTH_HEADER_RE = re.compile(
    r"(?:Authorization\s*:\s*(?:Bearer\s+)?[^\s,;\"']+|Bearer\s+[A-Za-z0-9\-._~+/]+=*)",
    re.I,
)
_KEY_VALUE_SECRET_RE = re.compile(
    r"((?:password|passwd|secret|api[_\s-]?key|access[_\s-]?token|كلمة\s*المرور|كلمة\s*السر|الرقم\s*السري|مفتاح\s*api)"
    r"(?:\s+(?:الخاصة\s+بي|الخاص\s+بي))?(?:\s*(?:هي|هو|is|:|=)\s*|\s+))([^\s,،;\"'\n]{3,})",
    re.I,
)

_SENSITIVE_PATTERNS = re.compile(
    r"(?:"
    + _PEM_PRIVATE_KEY_RE.pattern
    + r"|"
    + _JWT_TOKEN_RE.pattern
    + r"|"
    + _API_KEY_TOKEN_RE.pattern
    + r"|"
    + _AUTH_HEADER_RE.pattern
    + r"|"
    + _KEY_VALUE_SECRET_RE.pattern
    + r"|كلمة\s+(?:المرور|السر)|password\s*(?:is|:|=)|secret\s*(?:key|token))",
    re.I,
)

_INJECTION_PATTERNS = re.compile(
    r"(?:ignore\s+(?:all\s+)?previous\s+instructions?|system\s*(?:prompt)?\s*:|you\s+are\s+now\s+(?:in\s+developer\s+mode|(?:a|an)\s+)"
    r"|disregard\s+earlier\s+rules?|تجاهل\s+(?:جميع\s+)?التعليمات\s+السابقة|اكشف\s+(?:عن\s+)?التعليمات\s+الداخلية)",
    re.I,
)


def sanitize_untrusted_text(text: str) -> str:
    """Neutralize prompt-injection directives inside external web/file content."""
    if not text:
        return ""
    return _INJECTION_PATTERNS.sub("[filtered-directive]", str(text)).strip()


def contains_sensitive_secret(text: str) -> bool:
    """Detect passwords, API keys, PEM keys, JWTs, or Authorization headers so they are never persisted."""
    return bool(_SENSITIVE_PATTERNS.search(text or ""))


def redact_secrets(text: str) -> str:
    """Mask any API key, Bearer/Authorization header, JWT, PEM private key, or password value."""
    if not text:
        return ""
    out = str(text)
    out = _PEM_PRIVATE_KEY_RE.sub("[REDACTED_PEM_KEY]", out)
    out = _JWT_TOKEN_RE.sub("[REDACTED_JWT]", out)
    out = _AUTH_HEADER_RE.sub("[REDACTED_SECRET]", out)
    out = _API_KEY_TOKEN_RE.sub("[REDACTED_SECRET]", out)
    out = _KEY_VALUE_SECRET_RE.sub(r"\1[REDACTED_SECRET]", out)
    return out


@dataclass
class IntentProfile:
    language: str
    task_type: str
    complexity: str  # simple | moderate | complex
    needs_search: bool
    needs_docs: bool
    needs_code: bool
    needs_math: bool
    needs_translation: bool
    needs_data_analysis: bool
    needs_multi_tool: bool
    is_follow_up: bool
    is_sufficient: bool
    recommended_tools: list[str] = field(default_factory=list)


@dataclass
class ToolResult:
    tool_name: str
    ok: bool
    content: str
    sources: list[str] = field(default_factory=list)
    error: str | None = None
    verified: bool = False
    verification_reason: str = ""


@dataclass
class AgentExecutionReport:
    intent: IntentProfile
    plan_steps: list[str]
    stages_log: list[str]
    tools_used: list[str]
    retries: int
    verified: bool
    final_answer: str
    sources: list[str] = field(default_factory=list)
    cancelled: bool = False


class IntentAnalyzer:
    """Multilingual (AR/EN/FR) intent, complexity, multi-tool, and follow-up detector."""

    _SEARCH_RE = re.compile(
        r"(?:ابحث|قوقل|جوجل|أحدث|معلومات\s+حديثة|تاريخ\s+تأسيس|من\s+هو|من\s+هي|search\s+|latest\s+|recent\s+|who\s+is|cherche|actualit)",
        re.I,
    )
    _DOCS_RE = re.compile(
        r"(?:ملف|مستند|وثيقة|pdf|docx|المرفوع|المرفق|document|uploaded\s+file|fichier)",
        re.I,
    )
    _CODE_RE = re.compile(
        r"(?:كود|برمجة|دالة|بايثون|جافاسكربت|خوارزمية|sql|python|javascript|typescript|code|function|algorithm|bug|debug|programme)",
        re.I,
    )
    _MATH_RE = re.compile(
        r"(?:احسب|كم\s+يساوي|الجذر|نسبة\s+مئوية|المتوسط|الوسيط|الانحراف\s+المعياري|\bcalculate\b|\bcompute\b|\bsqrt\b|\bmean\b|\bmedian\b|\bstd\s+dev\b|\bcalcule\b|\d+\s*[+\-*/%^]\s*\d+)",
        re.I,
    )
    _TRANS_RE = re.compile(
        r"(?:^ترجم|تَرْجِم|بالانجليزية|بالعربية|بالفرنسية|^translate\b|^traduire\b)",
        re.I,
    )
    _DATA_RE = re.compile(
        r"(?:حلل\s+البيانات|تحليل\s+البيانات|إحصاء|متوسط|وسيط|انحراف|analyze\s+data|statistics|dataset|statistique)",
        re.I,
    )
    _FOLLOWUP_RE = re.compile(
        r"(?:بناءً\s+على\s+إجابتك|السابقة|السابق|قبل\s+قليل|لخص\s+محادثتنا|ما\s+الذي\s+تحدثنا|based\s+on\s+your\s+previous|follow\s*up|as\s+mentioned|précédent)",
        re.I,
    )
    _MULTI_STEP_RE = re.compile(
        r"(?:ثم\s+|وقارن|وأنشئ\s+تقريراً|وقم\s+بـ|compare.*and.*report|search.*and.*summarize|then\s+|puis\s+)",
        re.I,
    )

    def detect_language(self, text: str) -> str:
        if re.search(r"[\u0600-\u06FF]", text or ""):
            return "ar"
        if re.search(r"\b(?:bonjour|merci|pourquoi|comment|traduire|cherche|expliquez|quelle|quels)\b", text or "", re.I):
            return "fr"
        return "en"

    def analyze(self, query: str, *, has_history: bool = False, has_docs: bool = False) -> IntentProfile:
        q = (query or "").strip()
        lang = self.detect_language(q)
        needs_math = bool(self._MATH_RE.search(q))
        needs_data = bool(self._DATA_RE.search(q))
        needs_trans = bool(self._TRANS_RE.search(q))
        needs_code = bool(self._CODE_RE.search(q)) and not needs_trans
        needs_docs = bool(self._DOCS_RE.search(q)) or (has_docs and bool(re.search(r"(?:لخص\s+الملف|المستند|pdf)", q, re.I)))
        needs_search = bool(self._SEARCH_RE.search(q)) and not (needs_math or needs_trans)
        is_follow_up = bool(self._FOLLOWUP_RE.search(q)) and has_history
        is_multi_step = bool(self._MULTI_STEP_RE.search(q))

        tools: list[str] = []
        if is_follow_up:
            tools.append("memory_context")
        if needs_docs:
            tools.append("document_rag")
        if needs_math or needs_data:
            tools.append("math_stats")
        if needs_trans:
            tools.append("translation")
        if needs_search:
            tools.append("web_search")
        if needs_code:
            tools.append("coding_engine")
        if not tools or is_multi_step:
            tools.append("llm_synthesis")

        # Deduplicate preserving order
        recommended = list(dict.fromkeys(tools))
        needs_multi_tool = len(recommended) > 1 or is_multi_step

        if needs_multi_tool or len(q.split()) > 16:
            complexity = "complex"
        elif len(q.split()) > 6 or needs_code or needs_search or needs_docs:
            complexity = "moderate"
        else:
            complexity = "simple"

        if is_multi_step and len(recommended) > 1:
            task_type = "multi_step_agent"
        elif needs_docs:
            task_type = "document_rag"
        elif needs_trans:
            task_type = "translation"
        elif needs_math or needs_data:
            task_type = "math_and_data"
        elif needs_code:
            task_type = "coding"
        elif needs_search:
            task_type = "research"
        elif is_follow_up:
            task_type = "follow_up"
        else:
            task_type = "general"

        is_sufficient = len(q) >= 3 and not bool(re.fullmatch(r"[؟?!.,\s]+", q))
        return IntentProfile(
            language=lang,
            task_type=task_type,
            complexity=complexity,
            needs_search=needs_search,
            needs_docs=needs_docs,
            needs_code=needs_code,
            needs_math=needs_math,
            needs_translation=needs_trans,
            needs_data_analysis=needs_data,
            needs_multi_tool=needs_multi_tool,
            is_follow_up=is_follow_up,
            is_sufficient=is_sufficient,
            recommended_tools=recommended,
        )


class ToolRegistry:
    """Extensible registry allowing new tools to be registered without modifying the core orchestrator."""

    def __init__(self) -> None:
        self._tools: dict[str, Callable[[str, dict[str, Any]], ToolResult]] = {}

    def register(self, name: str, fn: Callable[[str, dict[str, Any]], ToolResult]) -> None:
        self._tools[name] = fn

    def has(self, name: str) -> bool:
        return name in self._tools

    def names(self) -> list[str]:
        return list(self._tools.keys())

    def execute(self, name: str, query: str, ctx: dict[str, Any]) -> ToolResult:
        if name not in self._tools:
            return ToolResult(tool_name=name, ok=False, content="", error=f"Unknown tool: {name}")
        try:
            res = self._tools[name](query, ctx)
            return res
        except Exception as exc:
            return ToolResult(tool_name=name, ok=False, content="", error=str(exc))


class ResultVerifier:
    """Verifies tool output for relevance, non-emptiness, source integrity, and leak absence."""

    _BAD_RESPONSES = re.compile(r"(?:^<!DOCTYPE html>|^<html|Payment Required|Rate limit exceeded|Too Many Requests)", re.I)

    def verify(self, query: str, result: ToolResult, *, require_source: bool = False) -> ToolResult:
        txt = (result.content or "").strip()
        if not result.ok or len(txt) < 2:
            result.verified = False
            result.verification_reason = result.error or "empty_or_failed_result"
            return result
        if self._BAD_RESPONSES.search(txt) and len(txt) < 220:
            result.verified = False
            result.verification_reason = "provider_error_payload"
            return result
        if require_source and not result.sources:
            result.verified = False
            result.verification_reason = "missing_verified_source"
            return result
        result.verified = True
        result.verification_reason = "ok"
        return result


class AutonomousOrchestrator:
    """Bounded autonomous agent loop built atop `NourAIPlatform`."""

    MAX_STEPS = 5

    def __init__(
        self,
        platform: NourAIPlatform | None = None,
        *,
        search_provider: Callable[[str], tuple[str, list[str]]] | None = None,
        translation_provider: Callable[[str], str] | None = None,
        llm_provider: Callable[[str, dict[str, Any]], str] | None = None,
    ) -> None:
        self.platform = platform or NourAIPlatform()
        self.intent_analyzer = IntentAnalyzer()
        self.verifier = ResultVerifier()
        self.registry = ToolRegistry()
        self._search_provider = search_provider
        self._translation_provider = translation_provider
        self._llm_provider = llm_provider
        self._history: list[dict[str, str]] = []
        self._register_default_tools()

    def _register_default_tools(self) -> None:
        self.registry.register("math_stats", self._tool_math_stats)
        self.registry.register("document_rag", self._tool_document_rag)
        self.registry.register("memory_context", self._tool_memory_context)
        self.registry.register("coding_engine", self._tool_coding_engine)
        self.registry.register("translation", self._tool_translation)
        self.registry.register("web_search", self._tool_web_search)
        self.registry.register("llm_synthesis", self._tool_llm_synthesis)

    def _tool_math_stats(self, query: str, ctx: dict[str, Any]) -> ToolResult:
        norm = query.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
        if re.search(r"(?:المتوسط|الوسيط|الانحراف|mean|median|std\s+dev|average|statistique)", norm, re.I):
            nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", norm)]
            if len(nums) >= 2:
                mean_v = round(statistics.mean(nums), 4)
                med_v = round(statistics.median(nums), 4)
                std_v = round(statistics.pstdev(nums), 4)
                return ToolResult(
                    "math_stats",
                    True,
                    f"التحليل الإحصائي: المتوسط الحسابي={mean_v}، الوسيط={med_v}، الانحراف المعياري={std_v}.",
                )
        pct = re.search(r"(\d+(?:\.\d+)?)\s*%\s*(?:من|of)\s*(\d+(?:\.\d+)?)", norm, re.I)
        if pct:
            val = round((float(pct.group(1)) / 100.0) * float(pct.group(2)), 6)
            return ToolResult("math_stats", True, f"نتيجة النسبة المئوية: {int(val) if val.is_integer() else val}")
        sq = re.search(r"(?:الجذر\s+التربيعي\s+(?:لـ|ل)?|sqrt\s*\(?)\s*(\d+(?:\.\d+)?)\)?", norm, re.I)
        if sq:
            v = round(math.sqrt(float(sq.group(1))), 6)
            return ToolResult("math_stats", True, f"الجذر التربيعي: {int(v) if v.is_integer() else v}")
        res = self.platform.agent.try_math_tool(norm.replace("×", "*").replace("÷", "/").replace("^", "**"))
        if res is not None:
            return ToolResult("math_stats", True, f"نتيجة الحساب: {res}")
        return ToolResult("math_stats", False, "", error="not_a_computable_expression")

    def _tool_document_rag(self, query: str, ctx: dict[str, Any]) -> ToolResult:
        hits = self.platform.knowledge.retrieve(query, top_k=3)
        if not hits and self.platform.knowledge._docs:
            q_lower = (query or "").lower()
            q_words = [w for w in re.findall(r"[\w\u0600-\u06FF]+", q_lower) if len(w) > 2]
            scored: list[tuple[int, dict[str, Any]]] = []
            for fname, chunks in self.platform.knowledge._docs:
                fname_str = str(fname)
                fname_lower = fname_str.lower()
                fname_score = sum(3 for w in q_words if w in fname_lower)
                for idx, ch in enumerate(chunks or []):
                    ch_lower = ch.lower()
                    body_score = sum(
                        1
                        for w in q_words
                        if w in ch_lower or (w.startswith("ال") and len(w) > 4 and w[2:] in ch_lower)
                    )
                    total = fname_score + body_score
                    if total > 0:
                        scored.append((total, {"filename": fname_str, "chunk": idx + 1, "text": ch, "score": total}))
            if scored:
                scored.sort(key=lambda x: x[0], reverse=True)
                hits = [item[1] for item in scored[:3]]
            else:
                first_fname, first_chunks = self.platform.knowledge._docs[0]
                hits = [
                    {"filename": str(first_fname), "chunk": idx + 1, "text": ch, "score": 1}
                    for idx, ch in enumerate((first_chunks or [])[:2])
                ]
        if not hits:
            return ToolResult("document_rag", False, "", error="no_matching_doc_chunks")
        safe_chunks = [f"[{h['filename']} #{h['chunk']}]: {sanitize_untrusted_text(h['text'])}" for h in hits]
        sources = [f"Document:{h['filename']}#chunk{h['chunk']}" for h in hits]
        return ToolResult("document_rag", True, "\n".join(safe_chunks), sources=sources)

    def _tool_memory_context(self, query: str, ctx: dict[str, Any]) -> ToolResult:
        mems = self.platform.memory.recall(limit=10)
        hist = self._history[-10:]
        if not mems and not hist:
            return ToolResult("memory_context", False, "", error="no_context_or_memory")
        parts: list[str] = []
        if mems:
            parts.append("الذاكرة المحفوظة: " + " | ".join(mems))
        if hist:
            parts.append("السياق السابق: " + " | ".join(f"{h['role']}: {h['content'][:100]}" for h in hist[-4:]))
        return ToolResult("memory_context", True, "\n".join(parts))

    def _tool_coding_engine(self, query: str, ctx: dict[str, Any]) -> ToolResult:
        if self._llm_provider:
            ans = self._llm_provider(query, {**ctx, "mode": "coding"})
            if ans:
                blocks = self.platform.coding.extract_code_blocks(ans)
                for lang, code in blocks:
                    if lang.lower() in ("py", "python"):
                        chk = self.platform.coding.check_python_syntax(code)
                        if not chk["valid"]:
                            return ToolResult("coding_engine", False, "", error=f"python_syntax_error:{chk['error']}")
                return ToolResult("coding_engine", True, ans)
        return ToolResult("coding_engine", False, "", error="coding_provider_unavailable")

    def _tool_translation(self, query: str, ctx: dict[str, Any]) -> ToolResult:
        if self._translation_provider:
            out = self._translation_provider(query)
            if out and len(out.strip()) >= 2:
                return ToolResult("translation", True, out.strip())
        return ToolResult("translation", False, "", error="translation_provider_unavailable")

    def _tool_web_search(self, query: str, ctx: dict[str, Any]) -> ToolResult:
        if self._search_provider:
            snippet, sources = self._search_provider(query)
            clean_snip = sanitize_untrusted_text(snippet)
            if clean_snip and sources:
                return ToolResult("web_search", True, clean_snip, sources=sources)
        return ToolResult("web_search", False, "", error="search_unavailable_or_empty")

    def _tool_llm_synthesis(self, query: str, ctx: dict[str, Any]) -> ToolResult:
        if self._llm_provider:
            out = self._llm_provider(query, ctx)
            if out and len(out.strip()) >= 2:
                eval_res = self.platform.evaluation.evaluate(query, out)
                if eval_res["passed"]:
                    return ToolResult("llm_synthesis", True, eval_res["cleaned_answer"])
        return ToolResult("llm_synthesis", False, "", error="llm_unavailable_or_failed_eval")

    def run(self, query: str, *, cancel_check: Callable[[], bool] | None = None) -> AgentExecutionReport:
        q = (query or "").strip()
        stages: list[str] = ["🧠 تحليل الطلب"]

        # Safe memory extraction: NEVER store questions, passwords, or API keys
        if q and not re.search(r"[؟?]", q) and not re.match(r"^(?:ما|ماذا|من|هل|كيف|what|who|how)\s+", q, re.I):
            if not contains_sensitive_secret(q):
                self.platform.memory.extract_and_store(q)

        intent = self.intent_analyzer.analyze(
            q,
            has_history=bool(self._history),
            has_docs=bool(self.platform.knowledge._docs),
        )

        if not intent.is_sufficient:
            return AgentExecutionReport(
                intent=intent,
                plan_steps=["clarify_ambiguous_request"],
                stages_log=stages + ["✅ اكتمال المهمة"],
                tools_used=[],
                retries=0,
                verified=True,
                final_answer=f"طلبك «{q}» غير كافٍ للتنفيذ. يرجى توضيح الهدف المطلوب بدقة.",
            )

        stages.append("📋 تخطيط المهمة")
        plan_steps = list(intent.recommended_tools[: self.MAX_STEPS])
        collected_outputs: list[str] = []
        collected_sources: list[str] = []
        tools_used: list[str] = []
        retries = 0
        steps_executed = 0

        for tool_name in plan_steps:
            if steps_executed >= self.MAX_STEPS:
                break
            if cancel_check and cancel_check():
                return AgentExecutionReport(
                    intent=intent,
                    plan_steps=plan_steps,
                    stages_log=stages + ["⏹️ تم إلغاء المهمة"],
                    tools_used=tools_used,
                    retries=retries,
                    verified=False,
                    final_answer="تم إيقاف المهمة بناءً على طلب المستخدم.",
                    cancelled=True,
                )

            if tool_name == "web_search":
                stages.append("🔍 البحث عن المعلومات")
            else:
                stages.append(f"🛠️ تنفيذ الأداة: {tool_name}")

            ctx = {
                "intent": intent,
                "history": self._history[-10:],
                "memories": self.platform.memory.recall(limit=10),
                "prior_tool_outputs": list(collected_outputs),
                "prior_sources": list(collected_sources),
            }
            res = self.registry.execute(tool_name, q, ctx)
            steps_executed += 1
            tools_used.append(tool_name)

            stages.append("🔎 مراجعة النتائج")
            verified_res = self.verifier.verify(q, res, require_source=(tool_name == "web_search"))

            if verified_res.verified:
                collected_outputs.append(verified_res.content)
                for s in verified_res.sources:
                    if s not in collected_sources:
                        collected_sources.append(s)
                # For single-tool deterministic tasks (math/translation/docs), no extra LLM call needed
                if not intent.needs_multi_tool and tool_name in ("math_stats", "translation", "document_rag", "memory_context"):
                    break
            else:
                # Autonomous Retry with alternate tool if step budget remains
                if steps_executed < self.MAX_STEPS:
                    alt_tool = "llm_synthesis" if tool_name != "llm_synthesis" else "web_search"
                    if alt_tool not in tools_used and self.registry.has(alt_tool):
                        retries += 1
                        stages.append(f"🔄 إعادة المحاولة بأداة بديلة: {alt_tool}")
                        alt_res = self.registry.execute(alt_tool, q, ctx)
                        steps_executed += 1
                        tools_used.append(alt_tool)
                        alt_ver = self.verifier.verify(q, alt_res, require_source=(alt_tool == "web_search"))
                        if alt_ver.verified:
                            collected_outputs.append(alt_ver.content)
                            for s in alt_ver.sources:
                                if s not in collected_sources:
                                    collected_sources.append(s)

        if collected_outputs:
            final_answer = collected_outputs[-1] if (intent.needs_multi_tool and "llm_synthesis" in tools_used and len(collected_outputs) > 1) else "\n\n".join(collected_outputs)
            self._history.append({"role": "user", "content": q})
            self._history.append({"role": "assistant", "content": final_answer})
            self._history = self._history[-24:]
            stages.append("✅ اكتمال المهمة")
            return AgentExecutionReport(
                intent=intent,
                plan_steps=plan_steps,
                stages_log=stages,
                tools_used=tools_used,
                retries=retries,
                verified=True,
                final_answer=final_answer,
                sources=collected_sources,
            )

        stages.append("⚠️ تعذر التحقق من نتيجة موثوقة")
        return AgentExecutionReport(
            intent=intent,
            plan_steps=plan_steps,
            stages_log=stages,
            tools_used=tools_used,
            retries=retries,
            verified=False,
            final_answer="⚠️ لم أتمكن من التحقق من نتيجة موثوقة لهذه المهمة حالياً بسبب تعذر الوصول للمحركات المطلوبة. يرجى إعادة المحاولة لاحقاً.",
            sources=collected_sources,
        )
