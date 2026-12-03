with tab4:
    from plotly.subplots import make_subplots
    st.subheader("🎯 波段決策與主力診斷室（OBV 雙線 + 法人籌碼）")

    default_list = "1303, 3105, 8046, 2368, 4989, 2313"
    col_in, col_btn = st.columns([4, 1])
    with col_in:
        input_codes = st.text_input("輸入台股代號（逗號分隔）", value=default_list, label_visibility="collapsed")
    with col_btn:
        run_scan = st.button("🚀 開始診斷", use_container_width=True)

    if run_scan:
        codes = [c.strip() for c in input_codes.split(",") if c.strip()]
        for sid in codes:
            with st.spinner(f"正在運算 {sid}..."):
                res = diagnose_stock(sid)

            if "error" in res:
                st.error(f"【{sid}】{res['error']}")
                continue

            with st.expander(f"【{res['stock_id']}】收盤 {res['close']} ({res['date']}) ｜ {res['verdict']}", expanded=True):
                # 診斷指標卡片
                c1, c2, c3 = st.columns(3)
                card_style = "background:#151e32; border:1px solid #1e293b; border-radius:10px; padding:12px 14px;"
                with c1:
                    st.markdown(f"<div style='{card_style}'><div style='font-size:12px;color:#94a3b8;'>OBV 雙線</div><div style='font-size:16px;font-weight:700;color:#f8fafc;margin-top:4px;'>{res['obv_relation']}</div></div>", unsafe_allow_html=True)
                with c2:
                    st.markdown(f"<div style='{card_style}'><div style='font-size:12px;color:#94a3b8;'>柱狀狀態</div><div style='font-size:16px;font-weight:700;color:#f8fafc;margin-top:4px;'>{res['hist_status']}</div></div>", unsafe_allow_html=True)
                with c3:
                    st.markdown(f"<div style='{card_style}'><div style='font-size:12px;color:#94a3b8;'>60日 Z-Score</div><div style='font-size:16px;font-weight:700;color:#f8fafc;margin-top:4px;'>{res['z_status']}</div></div>", unsafe_allow_html=True)

                st.caption(
                    f"法人籌碼 ({res['inst_date']}) ｜ "
                    f"外資 1日：{res['foreign_1d']:+.0f} 張 / 5日：{res['foreign_5d']:+.0f} 張 ｜ "
                    f"投信 1日：{res['trust_1d']:+.0f} 張 / 5日：{res['trust_5d']:+.0f} 張"
                )

                cdf = res["chart_df"]
                dates_str = cdf.index.strftime("%m-%d") # 轉為 MM-DD 格式，乾淨不冗長
                nz_th = res["near_zero_threshold"]

                # 柱狀體顏色判定：紅柱、綠柱、白柱
                bar_colors = [
                    "rgba(229, 231, 235, 0.75)" if abs(v) <= nz_th
                    else ("rgba(239, 68, 68, 0.85)" if v > 0 else "rgba(16, 185, 129, 0.85)")
                    for v in cdf["OBV_Hist"].fillna(0)
                ]

                # 建立上下雙子圖 (上圖收盤價，下圖 OBV 雙線與柱狀體)
                fig = make_subplots(
                    rows=2, cols=1,
                    shared_xaxes=True,
                    vertical_spacing=0.08,
                    row_heights=[0.38, 0.62],
                    specs=[[{}], [{"secondary_y": True}]],
                    subplot_titles=("📈 近 60 交易日收盤價走勢", "📊 OBV 雙線 + 柱狀體動能圖 (近 60 交易日)")
                )

                price_line_col = "#f87171" if res["blue_above_yellow"] else "#34d399"
                price_fill_col = "rgba(239, 68, 68, 0.12)" if res["blue_above_yellow"] else "rgba(16, 185, 129, 0.12)"

                # 上圖：收盤價走勢
                fig.add_trace(
                    go.Scatter(
                        x=dates_str, y=cdf["Close"],
                        name="收盤價", mode="lines",
                        line=dict(color=price_line_col, width=2.2),
                        fill="tozeroy", fillcolor=price_fill_col
                    ),
                    row=1, col=1
                )

                # 下圖副軸：紅綠動態柱狀體
                fig.add_trace(
                    go.Bar(
                        x=dates_str, y=cdf["OBV_Hist"],
                        name="動態柱狀體",
                        marker_color=bar_colors
                    ),
                    row=2, col=1, secondary_y=True
                )

                # 下圖主軸：OBV 藍線
                fig.add_trace(
                    go.Scatter(
                        x=dates_str, y=cdf["OBV"],
                        name="OBV 藍線", mode="lines",
                        line=dict(color="#38bdf8", width=2)
                    ),
                    row=2, col=1, secondary_y=False
                )

                # 下圖主軸：OBV 20日黃色虛線均線
                fig.add_trace(
                    go.Scatter(
                        x=dates_str, y=cdf["OBV_MA20"],
                        name="20日均線(黃)", mode="lines",
                        line=dict(color="#facc15", width=1.8, dash="dash")
                    ),
                    row=2, col=1, secondary_y=False
                )

                fig.update_layout(
                    height=520,
                    paper_bgcolor="#0d1321",
                    plot_bgcolor="#0d1321",
                    font=dict(color="#e2e8f0", size=11),
                    margin=dict(l=16, r=16, t=45, b=16),
                    hovermode="x unified",
                    legend=dict(
                        orientation="h",
                        yanchor="bottom", y=1.04,
                        xanchor="center", x=0.5
                    )
                )
                fig.update_xaxes(showgrid=False, tickangle=0, nticks=10)
                fig.update_yaxes(gridcolor="rgba(148,163,184,0.1)", side="right", row=1, col=1)
                fig.update_yaxes(gridcolor="rgba(148,163,184,0.1)", side="right", row=2, col=1, secondary_y=False)
                fig.update_yaxes(showgrid=False, showticklabels=False, row=2, col=1, secondary_y=True)

                st.plotly_chart(fig, use_container_width=True)