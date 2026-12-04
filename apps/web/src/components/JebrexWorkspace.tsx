"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { clearDraft, loadDraft, saveDraft } from "@/lib/draft-vault";
import { DICTIONARIES, type Locale } from "@/lib/i18n";
import {
  ceilTokenCostMicro,
  type ChatThread,
  type ChatTurn,
  estimateTokens,
  formatCredits,
  isPredominantlyArabicText,
  type LedgerEntry,
  probeBackendHealth,
  SELF_HOSTED_MODELS,
  generateSmartReply,
  type UserSessionState,
  type VoucherItem,
  WELCOME_GRANT_MICRO,
} from "@/lib/platform-client";
import { SafeMarkdown } from "@/lib/safe-markdown";

const STORAGE_STATE_KEY = "jebrex_v2_cloud_state";

interface PersistedSandboxState {
  locale: Locale;
  darkMode: boolean;
  apiBaseUrl: string;
  user: UserSessionState;
  availableMicro: number;
  reservedMicro: number;
  claimedWelcomeEmails: string[];
  redeemedByEmail: Record<string, string[]>;
  ledger: LedgerEntry[];
  vouchers: VoucherItem[];
  threads: ChatThread[];
}

function makeId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `id_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
}

function createInitialState(): PersistedSandboxState {
  const nowIso = new Date().toISOString();
  const initialThreadId = "thread-welcome";
  return {
    locale: "ar",
    darkMode: true,
    apiBaseUrl: process.env.NEXT_PUBLIC_API_BASE_URL ?? "",
    user: {
      email: "guest@jebrex.ai",
      displayName: "زائر JEBREX المجاني",
      emailVerified: true,
      welcomeGrantClaimed: true,
      csrfToken: "sandbox_csrf_token",
    },
    availableMicro: WELCOME_GRANT_MICRO,
    reservedMicro: 0,
    claimedWelcomeEmails: ["guest@jebrex.ai"],
    redeemedByEmail: {},
    ledger: [
      {
        id: "tx-welcome-init",
        direction: "CREDIT",
        txType: "WELCOME_GRANT",
        amountMicro: WELCOME_GRANT_MICRO,
        balanceAfterMicro: WELCOME_GRANT_MICRO,
        description: "منحة ترحيبية مجانية بعد تفعيل الحساب (~30 رسالة)",
        createdAt: nowIso,
      },
    ],
    vouchers: [
      {
        id: "vch-launch-50",
        codePlain: "JBX-FREE-2026-LAUNCH",
        codePrefix: "JBX-FREE-****",
        description: "قسيمة الإطلاق المجانية (+50.00 رصيد)",
        creditAmountMicro: 50_000_000,
        maxRedemptions: 100,
        redeemedCount: 0,
        status: "ACTIVE",
      },
      {
        id: "vch-beta-25",
        codePlain: "JBX-BETA-GIFT-25CR",
        codePrefix: "JBX-BETA-****",
        description: "هدية تجربة المنصة (+25.00 رصيد)",
        creditAmountMicro: 25_000_000,
        maxRedemptions: 50,
        redeemedCount: 0,
        status: "ACTIVE",
      },
    ],
    threads: [
      {
        id: initialThreadId,
        title: "مرحباً بك في JEBREX AI",
        modelSlug: "jebrex-flash",
        messages: [],
        updatedAt: nowIso,
      },
    ],
  };
}

export function JebrexWorkspace() {
  const [hydrated, setHydrated] = useState(false);
  const [state, setState] = useState<PersistedSandboxState>(createInitialState);
  const [activeThreadId, setActiveThreadId] = useState<string>("thread-welcome");
  const [selectedModelSlug, setSelectedModelSlug] = useState<string>("jebrex-flash");
  const [promptInput, setPromptInput] = useState<string>("");
  const [isStreaming, setIsStreaming] = useState<boolean>(false);
  const [liveApiConnected, setLiveApiConnected] = useState<boolean>(false);

  // Modals & Tabs
  const [walletModalOpen, setWalletModalOpen] = useState<boolean>(false);
  const [walletTab, setWalletTab] = useState<"summary" | "voucher" | "ledger" | "admin">("summary");
  const [authModalOpen, setAuthModalOpen] = useState<boolean>(false);
  const [authTab, setAuthTab] = useState<"register" | "login" | "verify">("register");
  const [settingsOpen, setSettingsOpen] = useState<boolean>(false);
  const [sidebarOpenMobile, setSidebarOpenMobile] = useState<boolean>(false);

  // Form states
  const [voucherCodeInput, setVoucherCodeInput] = useState<string>("JBX-FREE-2026-LAUNCH");
  const [newVoucherCredits, setNewVoucherCredits] = useState<string>("30");
  const [newVoucherDesc, setNewVoucherDesc] = useState<string>("قسيمة مجانية إضافية");
  const [authEmail, setAuthEmail] = useState<string>("");
  const [authPassword, setAuthPassword] = useState<string>("");
  const [authName, setAuthName] = useState<string>("");
  const [pendingVerifyEmail, setPendingVerifyEmail] = useState<string>("");
  const [pendingVerifyToken, setPendingVerifyToken] = useState<string>("");
  const [verifyTokenInput, setVerifyTokenInput] = useState<string>("");
  const [apiEndpointDraft, setApiEndpointDraft] = useState<string>("");
  const [sessionApiKeyDraft, setSessionApiKeyDraft] = useState<string>("");
  const [bannerNotice, setBannerNotice] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  const cancelStreamRef = useRef<boolean>(false);
  const chatScrollRef = useRef<HTMLDivElement | null>(null);

  const dict = DICTIONARIES[state.locale];

  // Hydrate persisted state cleanly on client mount
  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(STORAGE_STATE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw) as Partial<PersistedSandboxState>;
        setState((prev) => ({
          ...prev,
          ...parsed,
          threads: parsed.threads && parsed.threads.length > 0 ? parsed.threads : prev.threads,
        }));
        const firstId = parsed.threads?.[0]?.id;
        if (firstId) setActiveThreadId(firstId);
        if (parsed.apiBaseUrl !== undefined) setApiEndpointDraft(parsed.apiBaseUrl);
      }
      const sessionKey = window.sessionStorage.getItem("jebrex_session_llm_key") ?? "";
      if (sessionKey) setSessionApiKeyDraft(sessionKey);
    } catch {
      // Keep clean defaults
    }
    setHydrated(true);
  }, []);

  // Sync HTML lang, dir, and dark class + persist state
  useEffect(() => {
    if (!hydrated) return;
    document.documentElement.lang = state.locale;
    document.documentElement.dir = dict.dir;
    document.documentElement.classList.toggle("dark", state.darkMode);
    try {
      window.localStorage.setItem(STORAGE_STATE_KEY, JSON.stringify(state));
    } catch {
      // Ignore quota exceeded
    }
  }, [state, dict.dir, hydrated]);

  // Probe optional FastAPI Control Plane health
  useEffect(() => {
    if (!hydrated) return;
    let cancelled = false;
    if (!state.apiBaseUrl) {
      setLiveApiConnected(false);
      return;
    }
    probeBackendHealth(state.apiBaseUrl).then((ok) => {
      if (!cancelled) setLiveApiConnected(ok);
    });
    return () => {
      cancelled = true;
    };
  }, [state.apiBaseUrl, hydrated]);

  // Restore unsent draft from Draft Vault on conversation switch
  useEffect(() => {
    if (!hydrated) return;
    setPromptInput(loadDraft(activeThreadId));
  }, [activeThreadId, hydrated]);

  // Auto-scroll chat feed
  useEffect(() => {
    const el = chatScrollRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [state.threads, activeThreadId, isStreaming]);

  const activeThread: ChatThread = useMemo(() => {
    return (
      state.threads.find((t) => t.id === activeThreadId) ??
      state.threads[0] ?? {
        id: "fallback",
        title: dict.newChat,
        modelSlug: selectedModelSlug,
        messages: [],
        updatedAt: new Date().toISOString(),
      }
    );
  }, [state.threads, activeThreadId, dict.newChat, selectedModelSlug]);

  const activeModel = useMemo(() => {
    return SELF_HOSTED_MODELS.find((m) => m.slug === selectedModelSlug) ?? SELF_HOSTED_MODELS[0]!;
  }, [selectedModelSlug]);

  const notify = (kind: "ok" | "err", text: string) => {
    setBannerNotice({ kind, text });
    window.setTimeout(() => {
      setBannerNotice((cur) => (cur?.text === text ? null : cur));
    }, 4500);
  };

  const handleNewConversation = () => {
    const id = makeId();
    const nowIso = new Date().toISOString();
    const newThread: ChatThread = {
      id,
      title: dict.newChat,
      modelSlug: selectedModelSlug,
      messages: [],
      updatedAt: nowIso,
    };
    setState((prev) => ({ ...prev, threads: [newThread, ...prev.threads] }));
    setActiveThreadId(id);
    setPromptInput("");
    setSidebarOpenMobile(false);
  };

  const handleDeleteConversation = (id: string) => {
    setState((prev) => {
      const remaining = prev.threads.filter((t) => t.id !== id);
      if (remaining.length === 0) {
        const fresh: ChatThread = {
          id: makeId(),
          title: dict.newChat,
          modelSlug: selectedModelSlug,
          messages: [],
          updatedAt: new Date().toISOString(),
        };
        setActiveThreadId(fresh.id);
        return { ...prev, threads: [fresh] };
      }
      if (activeThreadId === id && remaining[0]) {
        setActiveThreadId(remaining[0].id);
      }
      return { ...prev, threads: remaining };
    });
  };

  const handleSendMessage = async (overridePrompt?: string) => {
    const raw = (overridePrompt ?? promptInput).trim();
    if (!raw || isStreaming) return;

    const promptTokens = estimateTokens(raw);
    const weightMilli = isPredominantlyArabicText(raw) ? activeModel.arabicWeightMilli : 1000;
    const worstCaseMicro = Math.max(
      1_000,
      ceilTokenCostMicro(promptTokens, activeModel.inputMicroPer1k, weightMilli) +
        ceilTokenCostMicro(256, activeModel.outputMicroPer1k, weightMilli)
    );

    if (state.availableMicro < worstCaseMicro) {
      notify(
        "err",
        `الرصيد المتاح (${formatCredits(state.availableMicro)}) أقل من الحجز المطلوب (${formatCredits(worstCaseMicro)}). افتح المحفظة لشحن قسيمة مجانية!`
      );
      setWalletModalOpen(true);
      setWalletTab("voucher");
      return;
    }

    // Live FastAPI Stream Path when connected to a running JEBREX API server
    const userTurnId = makeId();
    const assistantTurnId = makeId();
    const nowIso = new Date().toISOString();

    const userTurn: ChatTurn = {
      id: userTurnId,
      role: "user",
      status: "COMPLETED",
      content: raw,
      promptTokens,
      completionTokens: 0,
      createdAt: nowIso,
    };
    const placeholderAssistant: ChatTurn = {
      id: assistantTurnId,
      role: "assistant",
      status: "STREAMING",
      content: "",
      promptTokens,
      completionTokens: 0,
      createdAt: nowIso,
    };

    // Phase 1 (Tx1): Reserve worstCaseMicro atomically (`available -> reserved`)
    setPromptInput("");
    clearDraft(activeThread.id);
    cancelStreamRef.current = false;
    setIsStreaming(true);

    setState((prev) => ({
      ...prev,
      availableMicro: prev.availableMicro - worstCaseMicro,
      reservedMicro: prev.reservedMicro + worstCaseMicro,
      threads: prev.threads.map((t) =>
        t.id === activeThread.id
          ? {
              ...t,
              title: t.messages.length === 0 ? raw.slice(0, 44) : t.title,
              modelSlug: activeModel.slug,
              updatedAt: nowIso,
              messages: [...t.messages, userTurn, placeholderAssistant],
            }
          : t
      ),
    }));

    // Stream tokens progressively & support instant user Stop (3-Way Settlement!)
    let sessionKey = "";
    try {
      sessionKey = window.sessionStorage.getItem("jebrex_session_llm_key") ?? "";
    } catch {
      sessionKey = "";
    }
    const fullReply = await generateSmartReply({
      prompt: raw,
      modelSlug: activeModel.slug,
      history: activeThread.messages,
      apiBaseUrl: state.apiBaseUrl,
      sessionApiKey: sessionKey,
    });
    const words = fullReply.split(" ");
    let assembled = "";
    let generatedWords = 0;

    try {
      for (let i = 0; i < words.length; i++) {
        if (cancelStreamRef.current) {
          break;
        }
        const chunk = i === 0 ? (words[i] ?? "") : ` ${words[i] ?? ""}`;
        assembled += chunk;
        generatedWords += 1;
        const snapshotText = assembled;

        setState((prev) => ({
          ...prev,
          threads: prev.threads.map((t) =>
            t.id === activeThread.id
              ? {
                  ...t,
                  messages: t.messages.map((m) =>
                    m.id === assistantTurnId ? { ...m, content: snapshotText } : m
                  ),
                }
              : t
          ),
        }));
        await new Promise((resolve) => window.setTimeout(resolve, 18));
      }

      // Phase 2 (Tx2): Exact Settlement of generated tokens & instant refund of unused hold
      const outTokens = estimateTokens(assembled);
      const actualCost = Math.min(
        worstCaseMicro,
        ceilTokenCostMicro(promptTokens, activeModel.inputMicroPer1k, weightMilli) +
          ceilTokenCostMicro(outTokens, activeModel.outputMicroPer1k, weightMilli)
      );
      const refundedMicro = worstCaseMicro - actualCost;
      const finalStatus = cancelStreamRef.current && generatedWords < words.length ? "PARTIAL_STOPPED" : "COMPLETED";
      const settleIso = new Date().toISOString();

      setState((prev) => {
        const newAvail = prev.availableMicro + refundedMicro;
        const newReserved = Math.max(0, prev.reservedMicro - worstCaseMicro);
        const debitTx: LedgerEntry = {
          id: makeId(),
          direction: "DEBIT",
          txType: "SETTLEMENT_DEBIT",
          amountMicro: actualCost,
          balanceAfterMicro: newAvail,
          description: `تسوية محادثة (${activeModel.displayName} — ${promptTokens + outTokens} توكن)`,
          createdAt: settleIso,
        };
        return {
          ...prev,
          availableMicro: newAvail,
          reservedMicro: newReserved,
          ledger: actualCost > 0 ? [debitTx, ...prev.ledger] : prev.ledger,
          threads: prev.threads.map((t) =>
            t.id === activeThread.id
              ? {
                  ...t,
                  messages: t.messages.map((m) =>
                    m.id === assistantTurnId
                      ? {
                          ...m,
                          status: finalStatus,
                          completionTokens: outTokens,
                          settledMicro: actualCost,
                        }
                      : m
                  ),
                }
              : t
          ),
        };
      });
    } finally {
      setIsStreaming(false);
    }
  };

  const handleRedeemVoucher = (e: React.FormEvent) => {
    e.preventDefault();
    const normalized = voucherCodeInput.trim().toUpperCase().replace(/\s+/g, "-");
    if (normalized.length < 8) {
      notify("err", "صيغة رمز القسيمة غير صالحة.");
      return;
    }

    const voucher = state.vouchers.find(
      (v) => (v.codePlain ?? "").toUpperCase() === normalized
    );
    if (!voucher) {
      notify("err", "رمز القسيمة غير موجود. جرّب: JBX-FREE-2026-LAUNCH");
      return;
    }
    if (voucher.status === "REVOKED") {
      notify("err", "هذه القسيمة ملغاة إدارياً (410 VOUCHER_REVOKED) ولا يمكن صرفها.");
      return;
    }
    if (voucher.status === "EXHAUSTED" || voucher.redeemedCount >= voucher.maxRedemptions) {
      notify("err", "تم استنفاد الحد الأقصى لاستخدام هذه القسيمة.");
      return;
    }

    const emailKey = state.user.email.toLowerCase();
    const usedList = state.redeemedByEmail[emailKey] ?? [];
    if (usedList.includes(voucher.id)) {
      notify("err", "لقد قمت باسترداد هذه القسيمة مسبقاً على حسابك (409 VOUCHER_ALREADY_REDEEMED).");
      return;
    }

    const nowIso = new Date().toISOString();
    setState((prev) => {
      const nextAvail = prev.availableMicro + voucher.creditAmountMicro;
      const prevUsed = prev.redeemedByEmail[emailKey] ?? [];
      const tx: LedgerEntry = {
        id: makeId(),
        direction: "CREDIT",
        txType: "VOUCHER_GRANT",
        amountMicro: voucher.creditAmountMicro,
        balanceAfterMicro: nextAvail,
        description: `شحن رصيد مجاني عبر قسيمة (${voucher.codePrefix})`,
        createdAt: nowIso,
      };
      return {
        ...prev,
        availableMicro: nextAvail,
        redeemedByEmail: {
          ...prev.redeemedByEmail,
          [emailKey]: [...prevUsed, voucher.id],
        },
        vouchers: prev.vouchers.map((v) => {
          if (v.id !== voucher.id) return v;
          const nextCount = v.redeemedCount + 1;
          return {
            ...v,
            redeemedCount: nextCount,
            status: nextCount >= v.maxRedemptions ? "EXHAUSTED" : v.status,
          };
        }),
        ledger: [tx, ...prev.ledger],
      };
    });
    notify("ok", `تم شحن +${formatCredits(voucher.creditAmountMicro)} رصيد مجاني بنجاح!`);
  };

  const handleAdminCreateVoucher = (e: React.FormEvent) => {
    e.preventDefault();
    const creditsNum = Number.parseInt(newVoucherCredits, 10);
    if (!Number.isFinite(creditsNum) || creditsNum <= 0 || creditsNum > 10_000) {
      notify("err", "أدخل قيمة رصيد صحيحة بين 1 و 10000.");
      return;
    }
    const rand = Math.random().toString(36).slice(2, 6).toUpperCase();
    const rand2 = Math.random().toString(36).slice(2, 6).toUpperCase();
    const plain = `JBX-${rand}-${rand2}-FREE`;
    const created: VoucherItem = {
      id: makeId(),
      codePlain: plain,
      codePrefix: `JBX-${rand}-****`,
      description: newVoucherDesc.trim() || "قسيمة مجانية",
      creditAmountMicro: creditsNum * 1_000_000,
      maxRedemptions: 5,
      redeemedCount: 0,
      status: "ACTIVE",
    };
    setState((prev) => ({ ...prev, vouchers: [created, ...prev.vouchers] }));
    setVoucherCodeInput(plain);
    notify("ok", `تم إصدار القسيمة بنجاح: ${plain}`);
  };

  const handleAdminRevokeVoucher = (voucherId: string) => {
    setState((prev) => ({
      ...prev,
      vouchers: prev.vouchers.map((v) =>
        v.id === voucherId
          ? { ...v, status: "REVOKED", revokeReason: "إلغاء إداري فوري" }
          : v
      ),
    }));
    notify("ok", "تم إلغاء القسيمة فوراً وإيقاف أي استرداد مستقبلي لها.");
  };

  const handleRegisterAccount = (e: React.FormEvent) => {
    e.preventDefault();
    const normEmail = authEmail.trim().toLowerCase();
    if (!normEmail.includes("@") || authPassword.length < 12 || authName.trim().length < 2) {
      notify("err", "يرجى إدخال بريد صحيح وكلمة مرور من 12 حرفاً فأكثر واسم عرض صالح.");
      return;
    }
    const token = `verify_${Math.random().toString(36).slice(2, 12)}`;
    setPendingVerifyEmail(normEmail);
    setPendingVerifyToken(token);
    setVerifyTokenInput(token);
    setState((prev) => ({
      ...prev,
      user: {
        email: normEmail,
        displayName: authName.trim(),
        emailVerified: prev.claimedWelcomeEmails.includes(normEmail),
        welcomeGrantClaimed: prev.claimedWelcomeEmails.includes(normEmail),
        csrfToken: makeId(),
      },
      availableMicro: prev.claimedWelcomeEmails.includes(normEmail) ? prev.availableMicro : 0,
    }));
    setAuthTab("verify");
    notify(
      "ok",
      "تم إنشاء الحساب (الرصيد الآن 0.00 قبل توثيق البريد). أكمل خطوة التوثيق لاستلام 75.00 رصيد مجاني!"
    );
  };

  const handleVerifyEmail = (e: React.FormEvent) => {
    e.preventDefault();
    if (!pendingVerifyToken || verifyTokenInput.trim() !== pendingVerifyToken) {
      notify("err", "رمز توثيق البريد غير صالح أو استُخدم مسبقاً.");
      return;
    }
    const targetEmail = (pendingVerifyEmail || state.user.email).toLowerCase();
    const alreadyClaimed = state.claimedWelcomeEmails.includes(targetEmail);
    const nowIso = new Date().toISOString();

    setPendingVerifyToken(""); // Consume one-time token!
    setState((prev) => {
      if (prev.claimedWelcomeEmails.includes(targetEmail)) {
        return {
          ...prev,
          user: { ...prev.user, emailVerified: true, welcomeGrantClaimed: true },
        };
      }
      const nextAvail = prev.availableMicro + WELCOME_GRANT_MICRO;
      const grantTx: LedgerEntry = {
        id: makeId(),
        direction: "CREDIT",
        txType: "WELCOME_GRANT",
        amountMicro: WELCOME_GRANT_MICRO,
        balanceAfterMicro: nextAvail,
        description: `منحة ترحيبية لمرة واحدة بعد توثيق البريد (${targetEmail})`,
        createdAt: nowIso,
      };
      return {
        ...prev,
        availableMicro: nextAvail,
        claimedWelcomeEmails: [...prev.claimedWelcomeEmails, targetEmail],
        user: { ...prev.user, emailVerified: true, welcomeGrantClaimed: true },
        ledger: [grantTx, ...prev.ledger],
      };
    });

    setAuthModalOpen(false);
    if (alreadyClaimed) {
      notify("ok", "تم توثيق البريد (المنحة الترحيبية صُرفت لهذا البريد مسبقاً — لا يُمنح الرصيد مرتين).");
    } else {
      notify("ok", "تم توثيق البريد وصرف +75.00 رصيد مجاني ترحيبي لحسابك!");
    }
  };

  return (
    <div
      dir={dict.dir}
      className={`flex h-dvh w-full overflow-hidden ${
        state.darkMode ? "bg-slate-950 text-slate-100" : "bg-slate-50 text-slate-900"
      }`}
    >
      {/* Mobile Sidebar Backdrop */}
      {sidebarOpenMobile && (
        <div
          className="fixed inset-0 z-30 bg-black/60 md:hidden"
          onClick={() => setSidebarOpenMobile(false)}
        />
      )}

      {/* Sidebar */}
      <aside
        className={`fixed inset-y-0 z-40 flex w-72 flex-col border-e transition-transform md:static md:translate-x-0 ${
          state.darkMode ? "border-slate-800 bg-slate-900/95" : "border-slate-200 bg-white"
        } ${
          sidebarOpenMobile
            ? "translate-x-0"
            : dict.dir === "rtl"
            ? "translate-x-full"
            : "-translate-x-full"
        }`}
      >
        <div className="flex items-center justify-between border-b border-slate-800/60 p-4">
          <div className="flex items-center gap-2.5">
            <img src="/icon.svg" alt="JEBREX AI" className="h-8 w-8 rounded-lg" />
            <div>
              <div className="text-sm font-bold tracking-wide">JEBREX AI</div>
              <div className="text-[11px] text-emerald-500 font-medium">v2.0 • Free Credits</div>
            </div>
          </div>
          <button
            type="button"
            onClick={handleNewConversation}
            className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-emerald-500"
          >
            + {dict.newChat}
          </button>
        </div>

        {/* Conversations List */}
        <div className="flex-1 overflow-y-auto p-3 space-y-1.5">
          <div className="px-2 py-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            {dict.conversations}
          </div>
          {state.threads.map((t) => {
            const isCurrent = t.id === activeThread.id;
            return (
              <div
                key={t.id}
                className={`group flex items-center justify-between rounded-xl px-3 py-2 text-xs transition cursor-pointer ${
                  isCurrent
                    ? "bg-emerald-500/15 text-emerald-400 font-semibold border border-emerald-500/30"
                    : "hover:bg-slate-800/50 text-slate-300"
                }`}
                onClick={() => {
                  setActiveThreadId(t.id);
                  setSidebarOpenMobile(false);
                }}
              >
                <span className="truncate">{t.title}</span>
                <button
                  type="button"
                  aria-label="حذف المحادثة"
                  onClick={(ev) => {
                    ev.stopPropagation();
                    handleDeleteConversation(t.id);
                  }}
                  className="opacity-0 group-hover:opacity-100 rounded px-1.5 py-0.5 text-slate-400 hover:text-rose-400"
                >
                  ✕
                </button>
              </div>
            );
          })}
        </div>

        {/* Account & Locale Footer */}
        <div className="border-t border-slate-800/60 p-3 space-y-2.5 text-xs">
          <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-2.5">
            <div className="font-semibold truncate">{state.user.displayName}</div>
            <div className="text-[11px] text-slate-400 truncate">{state.user.email}</div>
            <div className="mt-2 flex gap-1.5">
              <button
                type="button"
                onClick={() => setAuthModalOpen(true)}
                className="flex-1 rounded-lg border border-slate-700 px-2 py-1 text-[11px] font-medium hover:bg-slate-800"
              >
                {dict.authTitle}
              </button>
              <button
                type="button"
                onClick={() => setSettingsOpen(true)}
                className="rounded-lg border border-slate-700 px-2 py-1 text-[11px] hover:bg-slate-800"
                title={dict.settingsBtn}
              >
                ⚙️
              </button>
            </div>
          </div>

          <div className="flex items-center justify-between gap-1">
            <div className="flex rounded-lg border border-slate-800 p-0.5">
              {(["ar", "en", "fr"] as Locale[]).map((loc) => (
                <button
                  key={loc}
                  type="button"
                  onClick={() => setState((prev) => ({ ...prev, locale: loc }))}
                  className={`rounded-md px-2.5 py-1 text-[11px] font-semibold uppercase ${
                    state.locale === loc
                      ? "bg-emerald-600 text-white"
                      : "text-slate-400 hover:text-white"
                  }`}
                >
                  {loc}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={() => setState((prev) => ({ ...prev, darkMode: !prev.darkMode }))}
              className="rounded-lg border border-slate-800 px-2.5 py-1 text-[11px]"
            >
              {state.darkMode ? "☀️" : "🌙"}
            </button>
          </div>
        </div>
      </aside>

      {/* Main Chat Area */}
      <main className="flex flex-1 flex-col min-w-0">
        {/* Top Navigation Bar */}
        <header
          className={`flex flex-wrap items-center justify-between gap-2 border-b px-4 py-2.5 ${
            state.darkMode ? "border-slate-800 bg-slate-950/90" : "border-slate-200 bg-white"
          }`}
        >
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setSidebarOpenMobile(true)}
              className="rounded-lg border border-slate-700 px-2.5 py-1.5 text-xs md:hidden"
              aria-label="القائمة"
            >
              ☰
            </button>
            <select
              aria-label="اختيار النموذج"
              value={selectedModelSlug}
              onChange={(e) => setSelectedModelSlug(e.target.value)}
              className={`rounded-xl border px-3 py-1.5 text-xs font-semibold focus:outline-none focus:ring-2 focus:ring-emerald-500 ${
                state.darkMode
                  ? "border-slate-700 bg-slate-900 text-slate-100"
                  : "border-slate-300 bg-slate-100 text-slate-900"
              }`}
            >
              {SELF_HOSTED_MODELS.map((m) => (
                <option key={m.slug} value={m.slug}>
                  {m.displayName} ({formatCredits(m.inputMicroPer1k)} / 1K)
                </option>
              ))}
            </select>

            <span
              className={`hidden sm:inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-medium ${
                liveApiConnected
                  ? "bg-emerald-500/15 text-emerald-400 border border-emerald-500/30"
                  : "bg-sky-500/15 text-sky-400 border border-sky-500/30"
              }`}
            >
              <span className="h-1.5 w-1.5 rounded-full bg-current" />
              {liveApiConnected ? dict.liveApiBadge : dict.previewSandboxBadge}
            </span>
          </div>

          {/* Live Free-Credits Wallet Pill */}
          <button
            type="button"
            onClick={() => {
              setWalletModalOpen(true);
              setWalletTab("summary");
            }}
            className="flex items-center gap-2 rounded-full border border-emerald-500/40 bg-emerald-500/10 px-3.5 py-1.5 text-xs font-bold text-emerald-400 transition hover:bg-emerald-500/20"
          >
            <span>💳 {formatCredits(state.availableMicro)}</span>
            <span className="text-[11px] font-medium opacity-90">{dict.freeCreditsLabel}</span>
            {state.reservedMicro > 0 && (
              <span className="rounded-full bg-amber-500/20 px-2 py-0.5 text-[10px] text-amber-300">
                ⏳ {formatCredits(state.reservedMicro)}
              </span>
            )}
          </button>
        </header>

        {/* Free-Credits Launch Policy Banner */}
        <div className="border-b border-emerald-500/20 bg-emerald-950/30 px-4 py-1.5 text-center text-[11px] text-emerald-300">
          🎁 {dict.freeModeBanner}
        </div>

        {/* Toast Notification */}
        {bannerNotice && (
          <div
            role="status"
            className={`mx-auto mt-3 max-w-2xl rounded-xl border px-4 py-2 text-xs font-medium shadow-lg ${
              bannerNotice.kind === "ok"
                ? "border-emerald-500/40 bg-emerald-950/90 text-emerald-200"
                : "border-rose-500/40 bg-rose-950/90 text-rose-200"
            }`}
          >
            {bannerNotice.text}
          </div>
        )}

        {/* Messages Feed */}
        <div ref={chatScrollRef} className="flex-1 overflow-y-auto px-4 py-6">
          <div className="mx-auto max-w-3xl space-y-5">
            {activeThread.messages.length === 0 ? (
              <div className="py-10 text-center space-y-6">
                <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-2xl border border-emerald-500/30 bg-emerald-500/10 shadow-inner">
                  <img src="/icon.svg" alt="JEBREX AI" className="h-11 w-11" />
                </div>
                <div className="space-y-2">
                  <h1 className="text-2xl font-extrabold tracking-tight">JEBREX AI</h1>
                  <p className="mx-auto max-w-lg text-sm text-slate-400">{dict.brandSubtitle}</p>
                  <p className="text-xs text-emerald-400 font-medium">{activeModel.descriptionAr}</p>
                </div>

                <div className="grid gap-3 sm:grid-cols-3 text-start">
                  {dict.starterPrompts.map((item, idx) => (
                    <button
                      key={idx}
                      type="button"
                      onClick={() => handleSendMessage(item.prompt)}
                      className={`rounded-2xl border p-4 text-xs transition hover:border-emerald-500/50 ${
                        state.darkMode
                          ? "border-slate-800 bg-slate-900/70 hover:bg-slate-900"
                          : "border-slate-200 bg-white hover:bg-slate-50"
                      }`}
                    >
                      <div className="font-bold mb-1.5 text-emerald-400">{item.title}</div>
                      <div className="text-slate-400 line-clamp-3">{item.prompt}</div>
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              activeThread.messages.map((msg) => (
                <div
                  key={msg.id}
                  className={`flex ${msg.role === "user" ? "justify-end" : "justify-start"}`}
                >
                  <div
                    className={`max-w-[88%] rounded-2xl px-4 py-3 ${
                      msg.role === "user"
                        ? "bg-emerald-600 text-white"
                        : state.darkMode
                        ? "border border-slate-800 bg-slate-900/90 text-slate-100"
                        : "border border-slate-200 bg-white text-slate-900"
                    }`}
                  >
                    {msg.role === "user" ? (
                      <p className="whitespace-pre-wrap text-sm leading-relaxed">{msg.content}</p>
                    ) : (
                      <>
                        <SafeMarkdown
                          content={msg.content || "..."}
                          copyLabel={dict.copyBtn}
                          copiedLabel={dict.copiedBtn}
                        />
                        {msg.status !== "STREAMING" && (
                          <div className="mt-2.5 flex flex-wrap items-center gap-3 border-t border-slate-800/60 pt-2 text-[11px] text-slate-400">
                            <span>النموذج: {activeThread.modelSlug}</span>
                            <span>التوكنات: {msg.promptTokens + msg.completionTokens}</span>
                            {msg.settledMicro !== undefined && (
                              <span className="text-emerald-400 font-medium">
                                خُصم: {formatCredits(msg.settledMicro)} كريدت
                              </span>
                            )}
                            {msg.status === "PARTIAL_STOPPED" && (
                              <span className="text-amber-400">(أُوقف البث وأُعيد فائض الحجز)</span>
                            )}
                          </div>
                        )}
                      </>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>

        {/* Composer */}
        <footer
          className={`border-t px-4 py-3 ${
            state.darkMode ? "border-slate-800 bg-slate-950" : "border-slate-200 bg-white"
          }`}
        >
          <div className="mx-auto flex max-w-3xl items-end gap-2">
            <textarea
              rows={2}
              value={promptInput}
              onChange={(e) => {
                const val = e.target.value;
                setPromptInput(val);
                saveDraft(activeThread.id, val);
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void handleSendMessage();
                }
              }}
              placeholder={dict.composerPlaceholder}
              className={`flex-1 resize-none rounded-2xl border px-4 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-emerald-500 ${
                state.darkMode
                  ? "border-slate-700 bg-slate-900 text-slate-100 placeholder-slate-500"
                  : "border-slate-300 bg-slate-50 text-slate-900 placeholder-slate-400"
              }`}
            />
            {isStreaming ? (
              <button
                type="button"
                onClick={() => {
                  cancelStreamRef.current = true;
                }}
                className="rounded-2xl bg-rose-600 px-5 py-3 text-xs font-bold text-white transition hover:bg-rose-500"
              >
                ⏹ {dict.stopBtn}
              </button>
            ) : (
              <button
                type="button"
                onClick={() => void handleSendMessage()}
                disabled={!promptInput.trim()}
                className="rounded-2xl bg-emerald-600 px-5 py-3 text-xs font-bold text-white transition hover:bg-emerald-500 disabled:opacity-40"
              >
                {dict.sendBtn}
              </button>
            )}
          </div>
        </footer>
      </main>

      {/* Wallet, Vouchers & Immutable Ledger Modal */}
      {walletModalOpen && (
        <div
          role="dialog"
          aria-modal="true"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
        >
          <div className="w-full max-w-2xl rounded-2xl border border-slate-700 bg-slate-900 p-5 text-slate-100 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-800 pb-3">
              <h2 className="text-base font-bold">💳 {dict.walletTitle}</h2>
              <button
                type="button"
                onClick={() => setWalletModalOpen(false)}
                className="rounded-lg px-2 py-1 text-slate-400 hover:bg-slate-800 hover:text-white"
              >
                ✕
              </button>
            </div>

            <div className="mt-3 flex flex-wrap gap-1.5 border-b border-slate-800 pb-3 text-xs">
              {(
                [
                  ["summary", dict.availableBalance],
                  ["voucher", dict.redeemVoucherTitle],
                  ["ledger", dict.ledgerTitle],
                  ["admin", dict.adminVouchersTab],
                ] as const
              ).map(([tabKey, label]) => (
                <button
                  key={tabKey}
                  type="button"
                  onClick={() => setWalletTab(tabKey)}
                  className={`rounded-xl px-3 py-1.5 font-semibold ${
                    walletTab === tabKey
                      ? "bg-emerald-600 text-white"
                      : "bg-slate-800 text-slate-300 hover:bg-slate-700"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>

            <div className="mt-4 max-h-[65vh] overflow-y-auto space-y-4 text-xs">
              {walletTab === "summary" && (
                <>
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div className="rounded-xl border border-emerald-500/30 bg-emerald-950/30 p-4">
                      <div className="text-slate-400">{dict.availableBalance}</div>
                      <div className="mt-1 text-2xl font-extrabold text-emerald-400">
                        {formatCredits(state.availableMicro)} <span className="text-xs">Credits</span>
                      </div>
                      <div className="mt-1 font-mono text-[11px] text-slate-400">
                        {state.availableMicro.toLocaleString()} micro_credits
                      </div>
                    </div>
                    <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
                      <div className="text-slate-400">{dict.reservedBalance}</div>
                      <div className="mt-1 text-2xl font-extrabold text-amber-400">
                        {formatCredits(state.reservedMicro)} <span className="text-xs">Credits</span>
                      </div>
                      <div className="mt-1 font-mono text-[11px] text-slate-400">
                        {state.reservedMicro.toLocaleString()} micro_credits
                      </div>
                    </div>
                  </div>

                  <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3.5 leading-relaxed text-slate-300">
                    ✅ {dict.welcomeGrantNote}
                  </div>

                  <div className="rounded-xl border border-amber-500/30 bg-amber-950/20 p-4 space-y-1.5">
                    <div className="font-bold text-amber-300">🕒 {dict.deferredPaymentTitle}</div>
                    <p className="leading-relaxed text-slate-300">{dict.deferredPaymentDesc}</p>
                  </div>
                </>
              )}

              {walletTab === "voucher" && (
                <form onSubmit={handleRedeemVoucher} className="space-y-3">
                  <label className="block font-semibold">{dict.redeemVoucherTitle}</label>
                  <input
                    type="text"
                    dir="ltr"
                    value={voucherCodeInput}
                    onChange={(e) => setVoucherCodeInput(e.target.value)}
                    placeholder={dict.voucherPlaceholder}
                    className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 font-mono text-sm text-emerald-300"
                  />
                  <div className="text-[11px] text-slate-400">
                    قسائم مجانية جاهزة للتجربة الآن:{" "}
                    <code className="text-emerald-400">JBX-FREE-2026-LAUNCH</code> (+50.00) أو{" "}
                    <code className="text-emerald-400">JBX-BETA-GIFT-25CR</code> (+25.00)
                  </div>
                  <button
                    type="submit"
                    className="rounded-xl bg-emerald-600 px-5 py-2.5 font-bold text-white hover:bg-emerald-500"
                  >
                    {dict.redeemBtn}
                  </button>
                </form>
              )}

              {walletTab === "ledger" && (
                <div className="space-y-2">
                  {state.ledger.length === 0 ? (
                    <div className="text-slate-400">{dict.noTransactions}</div>
                  ) : (
                    state.ledger.map((tx) => (
                      <div
                        key={tx.id}
                        className="flex items-center justify-between rounded-xl border border-slate-800 bg-slate-950/60 px-3.5 py-2.5"
                      >
                        <div>
                          <div className="font-semibold">{tx.description}</div>
                          <div className="font-mono text-[10px] text-slate-400">
                            {tx.txType} • الرصيد بعدها: {formatCredits(tx.balanceAfterMicro)}
                          </div>
                        </div>
                        <div
                          className={`font-mono font-bold ${
                            tx.direction === "CREDIT" ? "text-emerald-400" : "text-rose-400"
                          }`}
                        >
                          {tx.direction === "CREDIT" ? "+" : "-"}
                          {formatCredits(tx.amountMicro)}
                        </div>
                      </div>
                    ))
                  )}
                </div>
              )}

              {walletTab === "admin" && (
                <div className="space-y-4">
                  <form
                    onSubmit={handleAdminCreateVoucher}
                    className="grid gap-2.5 sm:grid-cols-3 rounded-xl border border-slate-800 bg-slate-950/60 p-3.5"
                  >
                    <input
                      type="number"
                      min={1}
                      max={10000}
                      value={newVoucherCredits}
                      onChange={(e) => setNewVoucherCredits(e.target.value)}
                      placeholder="قيمة الرصيد (Credits)"
                      className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2"
                    />
                    <input
                      type="text"
                      value={newVoucherDesc}
                      onChange={(e) => setNewVoucherDesc(e.target.value)}
                      placeholder="وصف القسيمة"
                      className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2"
                    />
                    <button
                      type="submit"
                      className="rounded-lg bg-emerald-600 px-3 py-2 font-bold text-white hover:bg-emerald-500"
                    >
                      {dict.createVoucherBtn}
                    </button>
                  </form>

                  <div className="space-y-2">
                    {state.vouchers.map((v) => (
                      <div
                        key={v.id}
                        className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-800 bg-slate-950/60 px-3.5 py-2.5"
                      >
                        <div>
                          <div className="font-mono font-bold text-emerald-300">
                            {v.codePlain ?? v.codePrefix}{" "}
                            <span className="text-slate-400">
                              (+{formatCredits(v.creditAmountMicro)} Credits)
                            </span>
                          </div>
                          <div className="text-[11px] text-slate-400">
                            {v.description} • الاستخدامات: {v.redeemedCount}/{v.maxRedemptions} • الحالة:{" "}
                            <span className="font-semibold">{v.status}</span>
                          </div>
                        </div>
                        {v.status === "ACTIVE" && (
                          <button
                            type="button"
                            onClick={() => handleAdminRevokeVoucher(v.id)}
                            className="rounded-lg border border-rose-500/40 bg-rose-950/50 px-3 py-1 text-rose-300 hover:bg-rose-900"
                          >
                            {dict.revokeBtn}
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Auth & One-Time Email Verification Modal */}
      {authModalOpen && (
        <div
          role="dialog"
          aria-modal="true"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
        >
          <div className="w-full max-w-md rounded-2xl border border-slate-700 bg-slate-900 p-5 text-slate-100 shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-slate-800 pb-3">
              <h2 className="text-base font-bold">🔐 {dict.authTitle}</h2>
              <button
                type="button"
                onClick={() => setAuthModalOpen(false)}
                className="rounded-lg px-2 py-1 text-slate-400 hover:bg-slate-800"
              >
                ✕
              </button>
            </div>

            <div className="flex gap-1.5 text-xs">
              {(
                [
                  ["register", dict.registerTab],
                  ["verify", dict.verifyTab],
                ] as const
              ).map(([k, lbl]) => (
                <button
                  key={k}
                  type="button"
                  onClick={() => setAuthTab(k)}
                  className={`flex-1 rounded-xl py-2 font-semibold ${
                    authTab === k ? "bg-emerald-600 text-white" : "bg-slate-800 text-slate-300"
                  }`}
                >
                  {lbl}
                </button>
              ))}
            </div>

            {authTab === "register" ? (
              <form onSubmit={handleRegisterAccount} className="space-y-3 text-xs">
                <div>
                  <label className="block mb-1 text-slate-300">{dict.nameLabel}</label>
                  <input
                    type="text"
                    required
                    minLength={2}
                    value={authName}
                    onChange={(e) => setAuthName(e.target.value)}
                    className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2"
                  />
                </div>
                <div>
                  <label className="block mb-1 text-slate-300">{dict.emailLabel}</label>
                  <input
                    type="email"
                    dir="ltr"
                    required
                    value={authEmail}
                    onChange={(e) => setAuthEmail(e.target.value)}
                    className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2"
                  />
                </div>
                <div>
                  <label className="block mb-1 text-slate-300">{dict.passwordLabel}</label>
                  <input
                    type="password"
                    dir="ltr"
                    required
                    minLength={12}
                    value={authPassword}
                    onChange={(e) => setAuthPassword(e.target.value)}
                    className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2"
                  />
                </div>
                <button
                  type="submit"
                  className="w-full rounded-xl bg-emerald-600 py-2.5 font-bold text-white hover:bg-emerald-500"
                >
                  {dict.submitRegister}
                </button>
              </form>
            ) : (
              <form onSubmit={handleVerifyEmail} className="space-y-3 text-xs">
                <p className="text-slate-300 leading-relaxed">{dict.welcomeGrantNote}</p>
                <input
                  type="text"
                  dir="ltr"
                  value={verifyTokenInput}
                  onChange={(e) => setVerifyTokenInput(e.target.value)}
                  placeholder="verify_..."
                  className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-emerald-300"
                />
                <button
                  type="submit"
                  className="w-full rounded-xl bg-emerald-600 py-2.5 font-bold text-white hover:bg-emerald-500"
                >
                  {dict.verifyBtn}
                </button>
              </form>
            )}
          </div>
        </div>
      )}

      {/* Connection Settings Modal */}
      {settingsOpen && (
        <div
          role="dialog"
          aria-modal="true"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
        >
          <div className="w-full max-w-md rounded-2xl border border-slate-700 bg-slate-900 p-5 text-slate-100 shadow-2xl space-y-4 text-xs">
            <div className="flex items-center justify-between border-b border-slate-800 pb-3">
              <h2 className="text-base font-bold">⚙️ {dict.settingsBtn}</h2>
              <button
                type="button"
                onClick={() => setSettingsOpen(false)}
                className="rounded-lg px-2 py-1 text-slate-400 hover:bg-slate-800"
              >
                ✕
              </button>
            </div>
            <div>
              <label className="block mb-1.5 text-slate-300">{dict.apiEndpointLabel}</label>
              <input
                type="url"
                dir="ltr"
                placeholder="http://127.0.0.1:8000"
                value={apiEndpointDraft}
                onChange={(e) => setApiEndpointDraft(e.target.value)}
                className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 font-mono"
              />
            </div>
            <div>
              <label className="block mb-1.5 text-slate-300">
                مفتاح استدلال اختياري للجلسة الحالية فقط (Bearer / Gemini Key — لا يُحفظ في الكوكيز)
              </label>
              <input
                type="password"
                dir="ltr"
                placeholder="sk-... / AIza..."
                value={sessionApiKeyDraft}
                onChange={(e) => setSessionApiKeyDraft(e.target.value)}
                className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 font-mono"
              />
            </div>
            <button
              type="button"
              onClick={() => {
                setState((prev) => ({ ...prev, apiBaseUrl: apiEndpointDraft.trim() }));
                try {
                  if (sessionApiKeyDraft.trim()) {
                    window.sessionStorage.setItem("jebrex_session_llm_key", sessionApiKeyDraft.trim());
                  } else {
                    window.sessionStorage.removeItem("jebrex_session_llm_key");
                  }
                } catch {
                  // Ignore sessionStorage block
                }
                setSettingsOpen(false);
                notify("ok", "تم حفظ إعدادات الاتصال بنجاح.");
              }}
              className="w-full rounded-xl bg-emerald-600 py-2.5 font-bold text-white hover:bg-emerald-500"
            >
              {dict.saveSettingsBtn}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
