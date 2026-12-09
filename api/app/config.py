from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parent.parent / ".env", extra="ignore"
    )

    database_url: str
    supabase_url: str
    supabase_service_key: str
    openrouter_api_key: str = ""
    llm_model: str = "openai/gpt-6-luna"
    # Some OpenRouter models don't support json_schema output; switch with the model.
    llm_structured_method: Literal["json_schema", "function_calling"] = "json_schema"
    resend_api_key: str = ""
    # SMTP wins over Resend when set (e.g. a local Mailpit at localhost:1025).
    smtp_host: str = ""
    smtp_port: int = 1025
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_starttls: bool = False
    email_from: str = "HR Recruitment <hr@example.com>"
    email_redirect_to: str = ""  # testing only: every email goes here instead, the real recipients in the subject
    web_origin: str = "http://localhost:3000"
    calcom_webhook_secret: str = ""
    calcom_api_key: str = ""  # makes each opened job's booking page; Pengaturan overrides it
    cron_secret: str = ""
    # Price per million tokens of LLM_MODEL on OpenRouter (USD), and the rupiah rate for reports.
    # shortcut: fixed numbers in settings; read OpenRouter's per-call cost if prices start to move often
    llm_input_usd_per_m: float = 2.0
    llm_output_usd_per_m: float = 10.0
    usd_idr: float = 18_500.0
    company_name: str = ""  # named to candidates in the confirmation email, form and WhatsApp messages
    # OpenWA REST API server; empty keeps WhatsApp off (email only). Never put the token in code or chat.
    openwa_url: str = ""  # OpenWA REST API base, e.g. https://wa.example.com/api
    openwa_api_key: str = ""
    openwa_session: str = ""  # the session's id (UUID), not its name
    email_reply_to: str = ""  # candidates' replies go here (Resend Inbound or Cloudflare Email Routing); empty: no Reply-To
    email_webhook_secret: str = ""  # the Email Worker signs each forwarded email with it; empty turns the webhook off
    resend_webhook_secret: str = ""  # Resend Inbound's webhook signing secret (whsec_…); empty turns /webhooks/resend off
    email_forward_to: str = ""  # HR's inbox: a copy of each reply Resend receives, the original attached; empty: none
    whatsapp_webhook_secret: str = ""  # the OpenWA webhook's secret (X-OpenWA-Signature); empty turns it off
    # Senders the WhatsApp webhook answers: comma-separated, in any form phone.normalize reads (0812…, +62 812…).
    # Empty: no inbound message is processed, unless WHATSAPP_ALLOW_ALL_NUMBERS is true.
    whatsapp_allowed_numbers: str = ""
    whatsapp_allow_all_numbers: bool = False
    # Pacing between outbound WhatsApp messages (ms) + 0-2000 ms random jitter; 0 disables delay.
    whatsapp_delay_between_messages_ms: int = 3000
    public_apply_daily_limit: int = 150  # /karir applications per WIB day; each costs one AI screening
    public_apply_per_minute: int = 20  # blunts a bot; a room of people behind one Wi-Fi stays well under it
    mcp_cv_url: str = ""  # the CV portal's MCP address; Pengaturan in the app overrides it
    mcp_cv_token: str = ""
    mcp_cv_email: str = ""  # base email for dummy CVs from the MCP portal; Pengaturan overrides it
    test_wa_number: str = ""  # HR's own phone, put on one imported CV only when HR asks
    intake_secret: str = ""  # the job portal's shared secret (X-Intake-Secret); empty turns intake off
    confirm_link_days: int = 7
    confirm_reminder_days: int = 2  # one reminder to a candidate who hasn't answered
    confirm_no_response_days: int = 4  # then HR sees "tidak membalas"
    # Allow running the morning routine more than once on the same day (useful for testing/demo)
    daily_rerun: bool = False
    # Practice mode: Manager + 2 workers in workshop-ai/ (off by default; the app uses its 2 built-in agents).
    workshop_w9_enabled: bool = False
    workshop_ai_dir: str = "../workshop-ai"  # api/ locally, /app in the image: both point at the repo's workshop-ai/
    workshop_manager: str = "agents/manager.py"  # jawaban/manager.py runs the answer version
    demo_stop_at_interview: bool = False  # True: the demo ends at the first interview (no offer action); off since 6 Dec 2026

    @field_validator("whatsapp_allow_all_numbers", mode="before")
    @classmethod
    def _blank_is_false(cls, value):
        # Compose passes an unset variable as "", which would otherwise stop the API at start: unset means the default
        return False if isinstance(value, str) and not value.strip() else value

    @field_validator("whatsapp_delay_between_messages_ms", mode="before")
    @classmethod
    def _blank_delay_is_default(cls, value):
        if isinstance(value, str) and not value.strip():
            return 3000
        return value

    @field_validator("whatsapp_delay_between_messages_ms")
    @classmethod
    def _non_negative_delay(cls, value: int) -> int:
        return max(0, value)


settings = Settings()
