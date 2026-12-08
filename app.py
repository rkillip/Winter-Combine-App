import math
import random
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

st.set_page_config(
    page_title="Launch Monitor Combine Scorer",
    page_icon="⛳",
    layout="wide",
)

YARDS_TO_METERS = 0.9144
METERS_TO_YARDS = 1.0 / YARDS_TO_METERS

FULL_COMBINE_TARGETS_YDS = [60, 70, 80, 90, 100, 120, 140, 160, 180, "Driver"]


def to_display(val_yds: float, unit: str) -> float:
    return val_yds * YARDS_TO_METERS if unit == "Meters" else val_yds


def to_yards(val_disp: float, unit: str) -> float:
    return val_disp * METERS_TO_YARDS if unit == "Meters" else val_disp


def score_approach_shot(carry_yds: float, offline_yds: float, target_yds: float) -> tuple[float, float, float]:
    """Returns (score_0_100, radial_error_yds, pct_error)."""
    if target_yds <= 0:
        return 0.0, 0.0, 0.0
    radial_err = math.sqrt((carry_yds - target_yds) ** 2 + offline_yds ** 2)
    pct_err = radial_err / target_yds
    if pct_err <= 0.0145:
        score = 100.0
    else:
        score = max(0.0, 100.0 * math.exp(-5.7 * (pct_err - 0.0145)))
    return round(score, 1), round(radial_err, 2), round(pct_err * 100, 2)


def score_driver_shot(
    carry_yds: float,
    offline_yds: float,
    target_carry_yds: float,
    fairway_half_width_yds: float = 15.0,
) -> tuple[float, float, float]:
    """Scores driver using distance relative to benchmark carry + offline dispersion from target line."""
    # Distance component: hitting target carry = 100; bonus up to +5 for extra carry, penalty for short carry
    carry_diff = carry_yds - target_carry_yds
    if carry_diff >= 0:
        dist_factor = min(1.05, 1.0 + (carry_diff / max(target_carry_yds, 1.0)) * 0.25)
    else:
        short_pct = abs(carry_diff) / max(target_carry_yds, 1.0)
        dist_factor = max(0.0, math.exp(-4.5 * short_pct))

    # Offline dispersion component: within 3 yds = 1.0, decays smoothly beyond fairway half-width
    abs_off = abs(offline_yds)
    if abs_off <= 3.0:
        disp_factor = 1.0
    else:
        disp_factor = max(0.0, math.exp(-0.032 * (abs_off - 3.0) * (15.0 / max(fairway_half_width_yds, 5.0))))

    score = min(100.0, max(0.0, 100.0 * dist_factor * disp_factor))
    radial_err = math.sqrt((min(0.0, carry_diff)) ** 2 + offline_yds ** 2)
    pct_err = radial_err / max(target_carry_yds, 1.0)
    return round(score, 1), round(radial_err, 2), round(pct_err * 100, 2)


def build_full_combine_sequence() -> list:
    """60 shots total: 3 shots per target (60 -> Driver), repeated twice."""
    round_seq = []
    for t in FULL_COMBINE_TARGETS_YDS:
        round_seq.extend([t] * 3)
    return round_seq + round_seq


def generate_random_targets(min_yds: int, max_yds: int, count: int = 16) -> list[int]:
    return [random.randint(min_yds, max_yds) for _ in range(count)]


def init_state():
    if "full_shots" not in st.session_state:
        st.session_state.full_shots = []
    if "wedge_targets" not in st.session_state:
        st.session_state.wedge_targets = generate_random_targets(50, 130, 16)
    if "wedge_shots" not in st.session_state:
        st.session_state.wedge_shots = []
    if "short_targets" not in st.session_state:
        st.session_state.short_targets = generate_random_targets(40, 70, 16)
    if "short_shots" not in st.session_state:
        st.session_state.short_shots = []


def render_dispersion_chart(df: pd.DataFrame, unit_label: str, title: str):
    fig = go.Figure()
    if not df.empty:
        fig.add_trace(
            go.Scatter(
                x=df["Offline"],
                y=df["Carry Diff"],
                mode="markers+text",
                text=[f"#{i+1}" for i in range(len(df))],
                textposition="top center",
                marker=dict(
                    size=11,
                    color=df["Score"],
                    colorscale="RdYlGn",
                    cmin=0,
                    cmax=100,
                    showscale=True,
                    colorbar=dict(title="Score"),
                    line=dict(width=1, color="black"),
                ),
                hovertemplate=(
                    "<b>Shot %{text}</b><br>"
                    f"Offline: %{{x:.1f}} {unit_label}<br>"
                    f"Carry vs Target: %{{y:+.1f}} {unit_label}<br>"
                    "Score: %{marker.color:.1f}<extra></extra>"
                ),
            )
        )
    fig.add_trace(
        go.Scatter(
            x=[0],
            y=[0],
            mode="markers",
            marker=dict(symbol="x", size=12, color="red"),
            name="Pin / Target",
        )
    )
    fig.add_hline(y=0, line_dash="dash", line_color="gray", opacity=0.5)
    fig.add_vline(x=0, line_dash="dash", line_color="gray", opacity=0.5)
    fig.update_layout(
        title=title,
        xaxis_title=f"Left (-) / Right (+) Dispersion ({unit_label})",
        yaxis_title=f"Short (-) / Long (+) vs Target ({unit_label})",
        height=380,
        margin=dict(l=20, r=20, t=40, b=20),
        showlegend=False,
    )
    st.plotly_chart(fig, use_container_width=True)


def render_combine_session(
    mode_key: str,
    title: str,
    subtitle: str,
    target_sequence: list,
    unit: str,
    driver_target_yds: float = 260.0,
    fairway_half_width_yds: float = 15.0,
    allow_regenerate: bool = False,
    regen_range: tuple[int, int] = (50, 130),
):
    unit_short = "m" if unit == "Meters" else "yds"
    shots_key = f"{mode_key}_shots"
    shots = st.session_state[shots_key]
    total_planned = len(target_sequence)
    current_idx = len(shots)

    st.subheader(title)
    st.caption(subtitle)

    # Top controls
    ctrl_cols = st.columns([1, 1, 2])
    with ctrl_cols[0]:
        if st.button("Reset Session", key=f"reset_{mode_key}", use_container_width=True):
            st.session_state[shots_key] = []
            if allow_regenerate:
                st.session_state[f"{mode_key}_targets"] = generate_random_targets(
                    regen_range[0], regen_range[1], total_planned
                )
            st.rerun()
    with ctrl_cols[1]:
        if st.button("Undo Last Shot", key=f"undo_{mode_key}", disabled=(current_idx == 0), use_container_width=True):
            st.session_state[shots_key].pop()
            st.rerun()

    # Metrics banner
    avg_score = round(sum(s["Score"] for s in shots) / len(shots), 1) if shots else 0.0
    m1, m2, m3 = st.columns(3)
    m1.metric("Overall Combine Score", f"{avg_score} / 100")
    m2.metric("Shots Completed", f"{current_idx} / {total_planned}")

    if current_idx < total_planned:
        raw_target = target_sequence[current_idx]
        if raw_target == "Driver":
            target_label = f"Driver (Benchmark: {to_display(driver_target_yds, unit):.0f} {unit_short})"
            target_yds = driver_target_yds
        else:
            target_yds = float(raw_target)
            target_label = f"{to_display(target_yds, unit):.1f} {unit_short}" if unit == "Meters" else f"{int(target_yds)} {unit_short}"
        m3.metric(f"Up Next (Shot #{current_idx + 1})", target_label)

        with st.form(key=f"form_{mode_key}", clear_on_submit=True):
            c1, c2, c3 = st.columns([1, 1, 1])
            default_carry = round(to_display(target_yds, unit), 1)
            carry_input = c1.number_input(
                f"Carry Distance ({unit_short})",
                min_value=0.0,
                max_value=500.0,
                value=float(default_carry),
                step=0.5,
            )
            offline_input = c2.number_input(
                f"Offline (- Left / + Right, {unit_short})",
                min_value=-150.0,
                max_value=150.0,
                value=0.0,
                step=0.5,
            )
            c3.write("")
            c3.write("")
            submitted = c3.form_submit_button("Log Shot", type="primary", use_container_width=True)

            if submitted:
                carry_yds = to_yards(carry_input, unit)
                offline_yds = to_yards(offline_input, unit)
                if raw_target == "Driver":
                    sc, rad_yds, pct_err = score_driver_shot(
                        carry_yds, offline_yds, driver_target_yds, fairway_half_width_yds
                    )
                    t_name = "Driver"
                else:
                    sc, rad_yds, pct_err = score_approach_shot(carry_yds, offline_yds, target_yds)
                    t_name = f"{int(target_yds)} yds"

                st.session_state[shots_key].append(
                    {
                        "Shot": current_idx + 1,
                        "Target_ID": t_name,
                        "Target_yds": target_yds,
                        "Carry_yds": carry_yds,
                        "Offline_yds": offline_yds,
                        "Radial_Err_yds": rad_yds,
                        "Error_Pct": pct_err,
                        "Score": sc,
                    }
                )
                st.rerun()
    else:
        m3.metric("Status", "Combine Complete!")
        st.success(f"All {total_planned} shots logged! Final Combine Score: **{avg_score}**")

    # Data & Visuals
    if shots:
        df_raw = pd.DataFrame(shots)
        df_disp = pd.DataFrame(
            {
                "Shot": df_raw["Shot"],
                "Target": [
                    "Driver"
                    if tid == "Driver"
                    else f"{to_display(ty, unit):.1f} {unit_short}"
                    if unit == "Meters"
                    else f"{int(ty)} {unit_short}"
                    for tid, ty in zip(df_raw["Target_ID"], df_raw["Target_yds"])
                ],
                f"Carry ({unit_short})": [round(to_display(c, unit), 1) for c in df_raw["Carry_yds"]],
                "Offline": [round(to_display(o, unit), 1) for o in df_raw["Offline_yds"]],
                "Carry Diff": [
                    round(to_display(c - t, unit), 1)
                    for c, t in zip(df_raw["Carry_yds"], df_raw["Target_yds"])
                ],
                "Score": df_raw["Score"],
            }
        )

        col_left, col_right = st.columns([1.15, 1])
        with col_left:
            render_dispersion_chart(df_disp, unit_short, "Shot Dispersion Relative to Target")
        with col_right:
            if mode_key == "full":
                st.markdown("**Average Score by Target**")
                summary = (
                    df_raw.groupby("Target_ID", sort=False)
                    .agg(Shots=("Score", "count"), Avg_Score=("Score", "mean"))
                    .reset_index()
                )
                summary["Avg_Score"] = summary["Avg_Score"].round(1)
                st.dataframe(summary, use_container_width=True, hide_index=True)

            st.markdown("**Shot Log**")
            st.dataframe(
                df_disp.rename(
                    columns={
                        "Offline": f"Offline ({unit_short})",
                        "Carry Diff": f"Carry +/- ({unit_short})",
                    }
                ),
                use_container_width=True,
                hide_index=True,
                height=240,
            )

        csv_bytes = df_disp.to_csv(index=False).encode("utf-8")
        st.download_button(
            label="Download Session CSV",
            data=csv_bytes,
            file_name=f"{mode_key}_combine_{unit.lower()}.csv",
            mime="text/csv",
            key=f"dl_{mode_key}",
        )


def main():
    init_state()

    st.title("⛳ Launch Monitor Combine Scorer")

    with st.sidebar:
        st.header("Settings")
        unit = st.radio("Distance Unit", ["Yards", "Meters"], horizontal=True)
        unit_short = "m" if unit == "Meters" else "yds"

        st.divider()
        st.subheader("Driver Benchmark (Full Combine)")
        default_drv = 238.0 if unit == "Meters" else 260.0
        drv_input = st.number_input(
            f"Target Driver Carry ({unit_short})",
            min_value=100.0,
            max_value=400.0,
            value=default_drv,
            step=1.0,
        )
        fw_default = 14.0 if unit == "Meters" else 15.0
        fw_input = st.number_input(
            f"Fairway Half-Width Tolerance ({unit_short})",
            min_value=5.0,
            max_value=40.0,
            value=fw_default,
            step=1.0,
        )
        driver_target_yds = to_yards(drv_input, unit)
        fairway_half_width_yds = to_yards(fw_input, unit)

    tab1, tab2, tab3 = st.tabs(
        ["Full Combine (60 Shots)", "Wedge Combine (50–130 yds)", "Shorter Wedges (40–70 yds)"]
    )

    with tab1:
        render_combine_session(
            mode_key="full",
            title="Full Combine (60 Shots)",
            subtitle="3 shots per target from 60 yds up to Driver, repeated twice (6 shots per target total).",
            target_sequence=build_full_combine_sequence(),
            unit=unit,
            driver_target_yds=driver_target_yds,
            fairway_half_width_yds=fairway_half_width_yds,
        )

    with tab2:
        render_combine_session(
            mode_key="wedge",
            title="Wedge Combine (16 Shots)",
            subtitle="16 randomized targets between 50 and 130 yards (converted automatically when Meters is active).",
            target_sequence=st.session_state.wedge_targets,
            unit=unit,
            allow_regenerate=True,
            regen_range=(50, 130),
        )

    with tab3:
        render_combine_session(
            mode_key="short",
            title="Shorter Wedges Combine (16 Shots)",
            subtitle="16 randomized targets between 40 and 70 yards (converted automatically when Meters is active).",
            target_sequence=st.session_state.short_targets,
            unit=unit,
            allow_regenerate=True,
            regen_range=(40, 70),
        )


if __name__ == "__main__":
    main()
