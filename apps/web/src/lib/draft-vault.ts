/**
 * Crash-safe local prompt draft vault (`draft-vault.ts`).
 * Preserves user unsent or interrupted prompts across network drops or 5xx faults.
 */

const PREFIX = "jebrex_draft_v2:";

export function saveDraft(conversationKey: string, content: string): void {
  if (typeof window === "undefined") return;
  try {
    const key = `${PREFIX}${conversationKey}`;
    if (!content.trim()) {
      window.localStorage.removeItem(key);
    } else {
      window.localStorage.setItem(key, content);
    }
  } catch {
    // Ignore storage quota errors safely
  }
}

export function loadDraft(conversationKey: string): string {
  if (typeof window === "undefined") return "";
  try {
    return window.localStorage.getItem(`${PREFIX}${conversationKey}`) ?? "";
  } catch {
    return "";
  }
}

export function clearDraft(conversationKey: string): void {
  saveDraft(conversationKey, "");
}
