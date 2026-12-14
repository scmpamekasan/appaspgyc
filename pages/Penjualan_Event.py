import hmac
import json
import os

import streamlit as st

import event_mode
st.caption(f"Loaded event_mode from: {event_mode.__file__}")

from event_mode import backup_event_store_to_supabase, render_event_page


st.set_page_config(
    page_title="Penjualan Event | Ayu Agency",
    page_icon="🎪",
    layout="wide",
    initial_sidebar_state="collapsed",
)


def _verify_admin_password(entered_password: str) -> bool:
    try:
        expected = st.secrets.get("ADMIN_PASSWORD")
    except FileNotFoundError:
        expected = None
    expected = expected or os.environ.get("ADMIN_PASSWORD")
    if not expected:
        st.error(
            "Password admin belum dikonfigurasi. Atur ADMIN_PASSWORD di "
            "Streamlit secrets atau environment."
        )
        return False
    return hmac.compare_digest(str(entered_password or ""), str(expected))


def _load_brand_options() -> list[str]:
    path = "master_brand_rokok.json"
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as file:
            brands = json.load(file)
    except (OSError, json.JSONDecodeError) as exc:
        st.warning(f"Master brand tidak dapat dibaca: {exc}")
        return []
    if not isinstance(brands, list):
        st.warning(
            "Format master brand tidak valid; pilihan brand Event tidak tersedia."
        )
        return []
    return [str(brand).strip() for brand in brands if str(brand).strip()]


render_event_page(
    brand_options=_load_brand_options(),
    verify_admin=_verify_admin_password,
    backup_callback=backup_event_store_to_supabase,
    home_callback=lambda: st.switch_page("pages/SPG_Reguler.py"),
)
