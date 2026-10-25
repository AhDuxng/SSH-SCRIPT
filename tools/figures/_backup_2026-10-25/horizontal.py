"""Render a four-panel horizontal alternative from existing figure CSVs."""
import style
import charts
import final
import design

def main():
    # At 7.16 inches in the paper, this 14.32-inch figure scales by 0.5.
    # 18 pt in the exported file therefore becomes 9 pt in the paper.
    style.FONT_SIZE = style.NUMBER_SIZE = style.TEXT_SIZE = 18.0
    charts.LABEL_SIZE = 18.0
    design.TEXT = design.NUMBER = design.LEGEND = 18.0
    design.COND_LABEL["real"] = "Cloud server"
    final.FONT = final.LEGEND_FONT = 18.0
    final.ROW_HEIGHT = 2.8
    style.apply()
    charts.ZOOM_RATIO = 0.0
    charts.SHARED_Y = False
    for workload in final.SPECS:
        final.build(workload, horizontal=True)
        for kind in ("range", "shaded"):
            design.workload_figure(workload, kind, horizontal=True)
    print(f"Created {3 * len(final.SPECS)} horizontal figures (PNG/PDF) in figures/horizontal")

if __name__ == "__main__":
    main()
