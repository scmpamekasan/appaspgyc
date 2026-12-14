import streamlit as st

from reportspg import run_app


st.set_page_config(
    page_title="AYU Agency | Laporan & Monitoring SPG",
    page_icon="📝",
    layout="wide",
    initial_sidebar_state="collapsed",
)

run_app()
