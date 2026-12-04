"""تحميل والتحقق من إعدادات المساعد العربي المحلي وبرومبت النظام ووضع التفكير."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml

ReasoningMode = Literal["off", "budget_64", "budget_256"]
VALID_REASONING_MODES: tuple[str, ...] = ("off", "budget_64", "budget_256")

DEFAULT_CONFIG_PATH = Path(r"D:\NourAI\assistant_v2\config\assistant_config.yaml")


@dataclass(frozen=True, slots=True)
class AssistantConfig:
    """كائن الإعدادات الموحّد القابل للتعديل من ملف YAML خارجي."""

    model_name: str
    gguf_path: Path
    llama_server_exe: Path
    context_size: int
    cpu_threads: int
    reasoning_mode: ReasoningMode
    reasoning_budget_tokens: int
    temperature: float
    top_p: float
    repeat_penalty: float
    max_visible_tokens: int
    stop_sequences: tuple[str, ...]
    system_prompt: str

    def with_reasoning_mode(self, mode: ReasoningMode) -> "AssistantConfig":
        """إرجاع نسخة من الإعدادات بوضع تفكير مختلف للمقارنة التجريبية."""
        if mode not in VALID_REASONING_MODES:
            raise ValueError(f"وضع التفكير غير مدعوم: {mode}")
        budget_map = {"off": 0, "budget_64": 64, "budget_256": 256}
        return AssistantConfig(
            model_name=self.model_name,
            gguf_path=self.gguf_path,
            llama_server_exe=self.llama_server_exe,
            context_size=self.context_size,
            cpu_threads=self.cpu_threads,
            reasoning_mode=mode,
            reasoning_budget_tokens=budget_map[mode],
            temperature=self.temperature,
            top_p=self.top_p,
            repeat_penalty=self.repeat_penalty,
            max_visible_tokens=self.max_visible_tokens,
            stop_sequences=self.stop_sequences,
            system_prompt=self.system_prompt,
        )


def load_assistant_config(config_path: Path = DEFAULT_CONFIG_PATH) -> AssistantConfig:
    """قراءة ملف الإعدادات YAML والتحقق من صحة القيم وبرومبت النظام."""
    if not config_path.is_file():
        raise FileNotFoundError(f"ملف الإعدادات غير موجود: {config_path}")

    raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    model_cfg = raw.get("model") or {}
    reas_cfg = raw.get("reasoning") or {}
    gen_cfg = raw.get("generation") or {}

    mode_str = str(reas_cfg.get("mode", "budget_64")).strip()
    if mode_str not in VALID_REASONING_MODES:
        raise ValueError(f"وضع التفكير '{mode_str}' غير صالح؛ القيم المسموحة: {VALID_REASONING_MODES}")

    budgets = reas_cfg.get("budgets") or {"off": 0, "budget_64": 64, "budget_256": 256}
    budget_tokens = int(budgets.get(mode_str, 0))
    if budget_tokens < 0:
        raise ValueError("ميزانية التفكير يجب أن تكون صفراً أو عدداً موجباً.")

    sys_prompt = str(raw.get("system_prompt") or "").strip()
    if len(sys_prompt) < 20:
        raise ValueError("برومبت النظام في ملف الإعدادات فارغ أو قصير جداً.")

    stops = tuple(str(s) for s in (gen_cfg.get("stop_sequences") or ["<|ifm|im_end|>", "<|endoftext|>"]))

    return AssistantConfig(
        model_name=str(model_cfg.get("name", "Jais-3-0.9B-Q4_K_M")),
        gguf_path=Path(str(model_cfg["gguf_path"])),
        llama_server_exe=Path(str(model_cfg["llama_server_exe"])),
        context_size=int(model_cfg.get("context_size", 2048)),
        cpu_threads=int(model_cfg.get("cpu_threads", 2)),
        reasoning_mode=mode_str,  # type: ignore[arg-type]
        reasoning_budget_tokens=budget_tokens,
        temperature=float(gen_cfg.get("temperature", 0.3)),
        top_p=float(gen_cfg.get("top_p", 0.9)),
        repeat_penalty=float(gen_cfg.get("repeat_penalty", 1.1)),
        max_visible_tokens=int(gen_cfg.get("max_visible_tokens", 256)),
        stop_sequences=stops,
        system_prompt=sys_prompt,
    )
