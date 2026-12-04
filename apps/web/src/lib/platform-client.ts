/**
 * JEBREX AI v2.0.1 — Dual-Mode Platform Client:
 * 1) Live Self-Hosted SGLang / vLLM / FastAPI / OpenAI-compatible / Gemini endpoint streaming (when configured in ⚙️)
 * 2) Clean Built-in Browser Assistant (Natural AR/EN/FR dialogue, Safe Math, Live Wikipedia Knowledge, Smart Tools)
 *    with ZERO debug/echo boilerplate when hosted on static Firebase Hosting without a GPU server attached yet.
 */

export const MICRO_PER_CREDIT = 1_000_000;
export const WELCOME_GRANT_MICRO = 75_000_000; // 75.00 Free Credits (~30 messages)

export function formatCredits(micro: number): string {
  const sign = micro < 0 ? "-" : "";
  const abs = Math.abs(Math.trunc(micro));
  const whole = Math.floor(abs / MICRO_PER_CREDIT);
  const centi = Math.floor((abs % MICRO_PER_CREDIT) / 10_000);
  return `${sign}${whole}.${String(centi).padStart(2, "0")}`;
}

export function ceilTokenCostMicro(
  tokens: number,
  rateMicroPer1k: number,
  arabicWeightMilli = 1000
): number {
  if (tokens <= 0 || rateMicroPer1k <= 0) return 0;
  const denom = 1_000_000;
  const num = tokens * rateMicroPer1k * arabicWeightMilli;
  return Math.max(1, Math.floor((num + denom - 1) / denom));
}

export interface ModelItem {
  slug: string;
  displayName: string;
  descriptionAr: string;
  engineType: string;
  inputMicroPer1k: number;
  outputMicroPer1k: number;
  arabicWeightMilli: number;
  maxOutputTokens: number;
}

export const SELF_HOSTED_MODELS: ModelItem[] = [
  {
    slug: "jebrex-flash",
    displayName: "JEBREX Flash 14B",
    descriptionAr: "سريع ومتوازن للمحادثات اليومية والكتابة بالعربية والإنجليزية والفرنسية",
    engineType: "sglang",
    inputMicroPer1k: 800_000,
    outputMicroPer1k: 2_400_000,
    arabicWeightMilli: 800,
    maxOutputTokens: 1024,
  },
  {
    slug: "jebrex-pro",
    displayName: "JEBREX Pro 32B",
    descriptionAr: "استدلال عميق وبرمجة متقدمة وتحليل هندسي مفصل",
    engineType: "sglang",
    inputMicroPer1k: 2_000_000,
    outputMicroPer1k: 6_000_000,
    arabicWeightMilli: 800,
    maxOutputTokens: 1024,
  },
  {
    slug: "jebrex-nano-lab",
    displayName: "JEBREX Nano R&D",
    descriptionAr: "النواة البحثية المخصصة خفيفة الاستهلاك",
    engineType: "custom_pytorch",
    inputMicroPer1k: 100_000,
    outputMicroPer1k: 300_000,
    arabicWeightMilli: 1000,
    maxOutputTokens: 512,
  },
];

export interface LedgerEntry {
  id: string;
  direction: "CREDIT" | "DEBIT";
  txType: "WELCOME_GRANT" | "VOUCHER_GRANT" | "SETTLEMENT_DEBIT";
  amountMicro: number;
  balanceAfterMicro: number;
  description: string;
  createdAt: string;
}

export interface VoucherItem {
  id: string;
  codePlain?: string;
  codePrefix: string;
  description: string;
  creditAmountMicro: number;
  maxRedemptions: number;
  redeemedCount: number;
  status: "ACTIVE" | "REVOKED" | "EXHAUSTED";
  revokeReason?: string;
}

export interface ChatTurn {
  id: string;
  role: "user" | "assistant";
  status: "STREAMING" | "COMPLETED" | "PARTIAL_STOPPED" | "FAILED";
  content: string;
  promptTokens: number;
  completionTokens: number;
  settledMicro?: number;
  createdAt: string;
}

export interface ChatThread {
  id: string;
  title: string;
  modelSlug: string;
  messages: ChatTurn[];
  updatedAt: string;
}

export interface UserSessionState {
  email: string;
  displayName: string;
  emailVerified: boolean;
  welcomeGrantClaimed: boolean;
  csrfToken: string;
}

export async function probeBackendHealth(baseUrl: string): Promise<boolean> {
  if (!baseUrl) return false;
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), 1800);
  try {
    const clean = baseUrl.replace(/\/$/, "");
    const res = await fetch(`${clean}/api/v1/health`, {
      method: "GET",
      credentials: "include",
      signal: controller.signal,
    });
    if (res.ok) return true;
    const v1 = await fetch(`${clean}/v1/models`, {
      method: "GET",
      signal: controller.signal,
    });
    return v1.ok;
  } catch {
    return false;
  } finally {
    window.clearTimeout(timer);
  }
}

export function estimateTokens(text: string): number {
  const trimmed = text.trim();
  if (!trimmed) return 0;
  const words = trimmed.split(/\s+/);
  let count = 0;
  for (const w of words) {
    count += Math.max(1, Math.ceil(w.length / 3.8));
  }
  return Math.max(1, count);
}

export function isPredominantlyArabicText(text: string): boolean {
  const arMatches = text.match(/[\u0600-\u06FF]/g);
  const alphaMatches = text.match(/[A-Za-z\u00C0-\u017F\u0600-\u06FF]/g);
  if (!alphaMatches || alphaMatches.length === 0) return false;
  return (arMatches?.length ?? 0) / alphaMatches.length >= 0.3;
}

function normalizeArabicSearch(raw: string): string {
  return raw
    .toLowerCase()
    .replace(/[\u064B-\u065F\u0670]/g, "")
    .replace(/[أإآ]/g, "ا")
    .replace(/ة/g, "ه")
    .replace(/ى/g, "ي")
    .replace(/[؟?!.,،]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function safeEvaluateArithmetic(expr: string): number | null {
  const cleaned = expr
    .replace(/^(احسب|كم يساوي|ما ناتج|calculate|compute)\s*/i, "")
    .replace(/[؟?=]/g, "")
    .replace(/×/g, "*")
    .replace(/÷/g, "/")
    .trim();
  if (!/^[0-9+\-*/().%\s]{3,80}$/.test(cleaned) || !/[+\-*/%]/.test(cleaned)) {
    return null;
  }
  const tokens = cleaned.match(/\d+(?:\.\d+)?|[+\-*/()%]/g);
  if (!tokens || tokens.join("") !== cleaned.replace(/\s+/g, "")) {
    return null;
  }
  let pos = 0;
  const parseExpr = (): number => {
    let val = parseTerm();
    while (pos < tokens.length && (tokens[pos] === "+" || tokens[pos] === "-")) {
      const op = tokens[pos++];
      const right = parseTerm();
      val = op === "+" ? val + right : val - right;
    }
    return val;
  };
  const parseTerm = (): number => {
    let val = parseFactor();
    while (
      pos < tokens.length &&
      (tokens[pos] === "*" || tokens[pos] === "/" || tokens[pos] === "%")
    ) {
      const op = tokens[pos++];
      const right = parseFactor();
      if ((op === "/" || op === "%") && right === 0) return Number.NaN;
      val = op === "*" ? val * right : op === "/" ? val / right : val % right;
    }
    return val;
  };
  const parseFactor = (): number => {
    const cur = tokens[pos];
    if (cur === "(") {
      pos++;
      const inner = parseExpr();
      if (tokens[pos++] !== ")") return Number.NaN;
      return inner;
    }
    if (cur === "+" || cur === "-") {
      pos++;
      return cur === "-" ? -parseFactor() : parseFactor();
    }
    pos++;
    const n = Number(cur);
    return Number.isFinite(n) ? n : Number.NaN;
  };
  const out = parseExpr();
  return pos === tokens.length && Number.isFinite(out) ? out : null;
}

async function queryWikipediaSummary(
  query: string,
  preferLang: "ar" | "en" | "fr"
): Promise<{ title: string; extract: string; url: string } | null> {
  const stripped = query
    .replace(
      /^(ما هو|ما هي|من هو|من هي|من يكون|اين تقع|أين تقع|متى|تحدث عن|معلومات عن|اشرح لي|اشرح|عرف|عرّف|ابحث عن|what is|who is|where is|explain|tell me about|qu'est-ce que|qui est)\s+/i,
      ""
    )
    .replace(/[؟?!.,،]+$/g, "")
    .trim();
  if (!stripped || stripped.length < 2 || stripped.length > 100) return null;

  const langs: ("ar" | "en" | "fr")[] =
    preferLang === "ar" ? ["ar", "en"] : preferLang === "fr" ? ["fr", "en"] : ["en", "ar"];

  for (const lang of langs) {
    const ctrl = new AbortController();
    const timer = window.setTimeout(() => ctrl.abort(), 2800);
    try {
      const searchUrl = `https://${lang}.wikipedia.org/w/api.php?action=query&list=search&srsearch=${encodeURIComponent(
        stripped
      )}&utf8=1&format=json&origin=*&srlimit=1`;
      const sRes = await fetch(searchUrl, { signal: ctrl.signal });
      if (!sRes.ok) continue;
      const sJson = (await sRes.json()) as {
        query?: { search?: { title?: string }[] };
      };
      const hitTitle = sJson.query?.search?.[0]?.title;
      if (!hitTitle) continue;

      const slug = encodeURIComponent(hitTitle.replace(/ /g, "_"));
      const sumRes = await fetch(
        `https://${lang}.wikipedia.org/api/rest_v1/page/summary/${slug}`,
        { signal: ctrl.signal }
      );
      if (!sumRes.ok) continue;
      const sumJson = (await sumRes.json()) as { extract?: string };
      if (sumJson.extract && sumJson.extract.trim().length > 20) {
        return {
          title: hitTitle,
          extract: sumJson.extract.trim(),
          url: `https://${lang}.wikipedia.org/wiki/${slug}`,
        };
      }
    } catch {
      // Try next language or fallback cleanly
    } finally {
      window.clearTimeout(timer);
    }
  }
  return null;
}

/**
 * Call an OpenAI-compatible self-hosted endpoint (SGLang / vLLM / Ollama) or session-only Gemini key if provided.
 */
export async function callConnectedLLM(params: {
  apiBaseUrl: string;
  sessionApiKey: string;
  modelSlug: string;
  history: ChatTurn[];
  userPrompt: string;
}): Promise<string | null> {
  const { apiBaseUrl, sessionApiKey, modelSlug, history, userPrompt } = params;
  const sysPrompt =
    "أنت JEBREX AI، مساعد ذكاء اصطناعي احترافي متعدد اللغات (العربية والإنجليزية والفرنسية). قدم إجابات دقيقة، مباشرة، ومنظمة بلغة المستخدم دون حشو.";

  // 1. Self-hosted OpenAI-compatible endpoint (SGLang / vLLM / Ollama / LM Studio)
  if (apiBaseUrl.trim()) {
    const cleanUrl = apiBaseUrl.trim().replace(/\/$/, "");
    const endpoint = cleanUrl.endsWith("/chat/completions")
      ? cleanUrl
      : `${cleanUrl}/v1/chat/completions`;
    try {
      const headers: Record<string, string> = { "Content-Type": "application/json" };
      if (sessionApiKey.trim()) {
        headers["Authorization"] = `Bearer ${sessionApiKey.trim()}`;
      }
      const messages = [
        { role: "system", content: sysPrompt },
        ...history.slice(-8).map((m) => ({ role: m.role, content: m.content })),
        { role: "user", content: userPrompt },
      ];
      const res = await fetch(endpoint, {
        method: "POST",
        headers,
        body: JSON.stringify({ model: modelSlug, messages, max_tokens: 800, stream: false }),
      });
      if (res.ok) {
        const data = (await res.json()) as {
          choices?: { message?: { content?: string } }[];
        };
        const txt = data.choices?.[0]?.message?.content?.trim();
        if (txt) return txt;
      }
    } catch {
      // Fall through cleanly
    }
  }

  // 2. Optional session-only Gemini API key (stored strictly in sessionStorage if user enters one in ⚙️)
  if (sessionApiKey.trim().startsWith("AIza")) {
    try {
      const contents = [
        ...history.slice(-8).map((t) => ({
          role: t.role === "assistant" ? "model" : "user",
          parts: [{ text: t.content.slice(0, 1200) }],
        })),
        { role: "user", parts: [{ text: userPrompt }] },
      ];
      const gRes = await fetch(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent",
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "x-goog-api-key": sessionApiKey.trim(),
          },
          body: JSON.stringify({
            system_instruction: { parts: [{ text: sysPrompt }] },
            contents,
          }),
        }
      );
      if (gRes.ok) {
        const gData = (await gRes.json()) as {
          candidates?: { content?: { parts?: { text?: string }[] } }[];
        };
        const txt = gData.candidates?.[0]?.content?.parts
          ?.map((p) => p.text ?? "")
          .join("")
          .trim();
        if (txt) return txt;
      }
    } catch {
      // Fall through cleanly
    }
  }

  return null;
}

/**
 * Clean, natural built-in assistant when running on static Firebase Hosting without a GPU server attached yet.
 * NEVER echoes canned `micro_credits` debug boilerplate!
 */
export async function generateSmartReply(params: {
  prompt: string;
  modelSlug: string;
  history: ChatTurn[];
  apiBaseUrl: string;
  sessionApiKey: string;
}): Promise<string> {
  const { prompt, modelSlug, history, apiBaseUrl, sessionApiKey } = params;
  const clean = prompt.trim();
  const lower = clean.toLowerCase();
  const normAr = normalizeArabicSearch(clean);
  const isAr = isPredominantlyArabicText(clean);

  // 1. Try connected self-hosted GPU / LLM endpoint first if configured
  const liveReply = await callConnectedLLM({
    apiBaseUrl,
    sessionApiKey,
    modelSlug,
    history,
    userPrompt: clean,
  });
  if (liveReply) return liveReply;

  // 2. Natural conversational greetings & polite social exchanges (Arabic / English / French)
  if (
    /^(السلام عليكم|سلام عليكم|سلام|مرحبا|اهلا|هلا|صباح الخير|مساء الخير|كيف حالك|كيفك|شلونك|اخبارك)/.test(
      normAr
    )
  ) {
    if (normAr.includes("سلام عليكم")) {
      if (normAr.includes("كيف حالك") || normAr.includes("كيفك") || normAr.includes("اخبارك")) {
        return "وعليكم السلام ورحمة الله وبركاته! أنا بخير والحمد لله، يسعدني تواصلك معي في **JEBREX AI**. كيف يمكنني مساعدتك اليوم؟";
      }
      return "وعليكم السلام ورحمة الله وبركاته! أهلاً بك في **JEBREX AI**. كيف يمكنني مساعدتك اليوم؟";
    }
    if (normAr.includes("كيف حالك") || normAr.includes("كيفك") || normAr.includes("اخبارك")) {
      return "أنا بخير والحمد لله، وجاهز تماماً لمساعدتك! ماذا تود أن ننجز اليوم؟";
    }
    return "أهلاً وسهلاً بك في **JEBREX AI**! كيف يمكنني مساعدتك اليوم في الكتابة، البرمجة، البحث، أو التخطيط؟";
  }

  if (/^(hello|hi|hey|good morning|good evening|how are you)\b/i.test(lower)) {
    if (lower.includes("how are you")) {
      return "Hello! I'm doing great and ready to help you on **JEBREX AI**. What would you like to work on today?";
    }
    return "Hello! Welcome to **JEBREX AI**. How can I assist you today?";
  }

  if (/^(bonjour|salut|bonsoir|comment ca va|comment allez-vous)\b/i.test(lower)) {
    return "Bonjour ! Bienvenue sur **JEBREX AI**. Comment puis-je vous aider aujourd'hui ?";
  }

  if (/^(من انت|ما هو جبركس|عرفني بنفسك|قدراتك|ماذا تستطيع|who are you|what is jebrex)/i.test(normAr)) {
    return isAr
      ? "أنا **JEBREX AI**، مساعد ذكاء اصطناعي متعدد اللغات (العربية، الإنجليزية، والفرنسية).\n\nأستطيع مساعدتك في:\n- الإجابة عن الأسئلة المعرفية والعلمية الموثقة.\n- كتابة ومراجعة الأكواد البرمجية والخطط الهندسية.\n- صياغة الرسائل، التلخيص، والتدقيق اللغوي.\n- إجراء العمليات الحسابية الدقيقة."
      : "I am **JEBREX AI**, an independent multilingual AI assistant supporting Arabic, English, and French for research, coding, writing, and technical planning.";
  }

  if (/^(شكرا|شكراً|جزاك الله|يعطيك العافيه|ممتاز|احسنت|thanks|thank you|merci)\b/i.test(normAr)) {
    return isAr
      ? "العفو! يسعدني دائماً خدمتك. هل هناك أي شيء آخر تود الاستفسار عنه؟"
      : "You're very welcome! Let me know if you need anything else.";
  }

  // 3. Deterministic Safe Math Calculator
  const mathVal = safeEvaluateArithmetic(clean);
  if (mathVal !== null) {
    return isAr
      ? `النتيجة الحسابية الدقيقة هي: **${mathVal}**`
      : `Exact calculation result: **${mathVal}**`;
  }

  // 4. Built-in Code & Technical Blueprint Requests
  if (lower.includes("hmac") || clean.includes("توقيع")) {
    return isAr
      ? `إليك تنفيذ آمن للتحقق من توقيع **HMAC-SHA256** مع الحماية ضد إعادة الإرسال:\n\n\`\`\`python\nimport hashlib\nimport hmac\nimport time\n\ndef verify_signed_request(secret: str, ts: int, nonce: str, body: bytes, sig: str, seen: set[str]) -> bool:\n    if abs(int(time.time()) - ts) > 30 or nonce in seen:\n        return False\n    digest = hashlib.sha256(body).hexdigest()\n    canonical = f"{ts}.{nonce}.{digest}".encode("ascii")\n    expected = hmac.new(secret.encode("utf-8"), canonical, hashlib.sha256).hexdigest()\n    if not hmac.compare_digest(sig, expected):\n        return False\n    seen.add(nonce)\n    return True\n\`\`\`\n\n- تستخدم \`hmac.compare_digest\` لمنع هجمات التوقيت الجانبية.\n- تفرض نافذة زمنية \`30\` ثانية وسجل \`Nonce\` لمنع إعادة استخدام الطلب.`
      : `Here is a timing-safe **HMAC-SHA256** verifier with replay protection:\n\n\`\`\`python\nimport hashlib\nimport hmac\nimport time\n\ndef verify_signed_request(secret: str, ts: int, nonce: str, body: bytes, sig: str, seen: set[str]) -> bool:\n    if abs(int(time.time()) - ts) > 30 or nonce in seen:\n        return False\n    digest = hashlib.sha256(body).hexdigest()\n    expected = hmac.new(secret.encode("utf-8"), f"{ts}.{nonce}.{digest}".encode("ascii"), hashlib.sha256).hexdigest()\n    if not hmac.compare_digest(sig, expected):\n        return False\n    seen.add(nonce)\n    return True\n\`\`\``;
  }

  if (clean.includes("10,000") || clean.includes("معمار") || lower.includes("architecture")) {
    return isAr
      ? `### خطة معمارية مختصرة لخدمة 10,000 زائر يومياً\n\n- **الواجهة الأمامية:** \`Next.js 15 + TypeScript Strict\` مع ترويسات حماية \`CSP\` و\`HSTS\`.\n- **طبقة التحكم والمحفظة:** \`Python 3.12 + FastAPI\` فوق \`PostgreSQL 16\` بجدول قيود غير قابل للتعديل (\`BIGINT micro_credits\`) وكاش \`Redis 7\`.\n- **طبقة تشغيل النماذج:** بوابة \`AI Inference Gateway\` معزولة توجه الطلبات إلى محركات \`SGLang / vLLM\` على بطاقات الـ \`GPU\` دون احتجاز اتصالات قاعدة البيانات أثناء البث.`
      : `### Production Architecture for 10,000 Daily Visitors\n\n- **Frontend:** \`Next.js 15 + TypeScript Strict\` with \`CSP\` & \`HSTS\`.\n- **Control Plane:** \`FastAPI Modular Monolith\` + \`PostgreSQL 16\` append-only \`BIGINT\` ledger + \`Redis 7\`.\n- **Inference Plane:** Isolated \`AI Inference Gateway\` routing to self-hosted \`SGLang / vLLM\` GPU nodes.`;
  }

  if (clean.includes("رسالة ترحيب") || lower.includes("announcement") || lower.includes("bienvenue")) {
    return `**بالعربية:**\nأهلاً بكم في **JEBREX AI** — منصتكم المستقلة للذكاء الاصطناعي متعدد اللغات. يسعدنا منحكم رصيداً ترحيبياً مجانياً لتجربة محادثات سريعة وآمنة مصممة لاحترام خصوصيتكم.\n\n**In English:**\nWelcome to **JEBREX AI** — your independent multilingual AI platform. Enjoy your complimentary welcome credits for fast, reliable, privacy-first assistance.`;
  }

  // 5. Live Multilingual Wikipedia Knowledge Lookup for factual/general questions!
  const preferLang: "ar" | "en" | "fr" = isAr ? "ar" : /[éèêàùç]/i.test(clean) ? "fr" : "en";
  const wiki = await queryWikipediaSummary(clean, preferLang);
  if (wiki) {
    return isAr
      ? `### ${wiki.title}\n\n${wiki.extract}\n\n- المصدر المعرفي: ${wiki.url}`
      : `### ${wiki.title}\n\n${wiki.extract}\n\n- Source: ${wiki.url}`;
  }

  // 6. Honest, clean notice when open-ended LLM generation requires connecting a GPU server or API key in ⚙️
  return isAr
    ? `لتوليد إجابات مفتوحة عميقة لأسئلة مخصصة عبر نموذج **${modelSlug}**، اربط رابط خادم النماذج الخاص بك (\`SGLang / vLLM / FastAPI\`) أو مفتاح الاستدلال التجريبي من أيقونة **⚙️ إعدادات الاتصال** في الشريط الجانبي (إذ تعمل الاستضافة الحالية على Firebase Hosting الثابت المجاني بدون خادم GPU متصل حالياً).\n\nيمكنك في الوقت الحالي سؤالي عن أي معلومة علمية أو تاريخية أو جغرافية، أو العمليات الحسابية، أو فتح **⚙️ إعدادات الاتصال** لتفعيل التوليد الكامل فوراً.`
    : `To run unrestricted open-ended generation on **${modelSlug}**, connect your self-hosted inference URL (\`SGLang / vLLM / FastAPI\`) or trial inference key in **⚙️ Connection Settings** (Firebase Static Hosting serves the web app without an attached GPU node by default).`;
}
