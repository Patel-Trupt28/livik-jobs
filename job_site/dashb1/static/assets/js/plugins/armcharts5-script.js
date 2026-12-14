am5.ready(function () {
    var chartDiv = document.getElementById("chartdiv");
    if (!chartDiv) {
        return;
    }

    var statsUrl = chartDiv.getAttribute("data-stats-url");

    function isDarkTheme() {
        return (
            document.documentElement.classList.contains("layout-dark") ||
            document.body.classList.contains("layout-dark")
        );
    }

    function getThemePalette() {
        var dark = isDarkTheme();
        return {
            labelColor: am5.color(dark ? 0x85858b : 0x737373),
            legendColor: am5.color(dark ? 0xa1a1a6 : 0x525252),
            gridColor: am5.color(dark ? 0xededed : 0x171717),
            accent: am5.color(dark ? 0x2563eb : 0x1d4ed8),
            neutral: am5.color(dark ? 0x85858b : 0x737373),
            positive: am5.color(dark ? 0x4cc38a : 0x16a34a),
            tooltipBg: am5.color(dark ? 0x19191b : 0xffffff),
            tooltipBorder: am5.color(dark ? 0x2e2e32 : 0xe5e5e5),
            tooltipText: am5.color(dark ? 0xededed : 0x171717)
        };
    }

    function buildMonthLabels(count) {
        var labels = [];
        var now = new Date();
        now.setDate(1);
        now.setHours(0, 0, 0, 0);
        for (var i = count - 1; i >= 0; i--) {
            var d = new Date(now.getFullYear(), now.getMonth() - i, 1);
            labels.push(d.toLocaleString("en-US", { month: "short" }));
        }
        return labels;
    }

    function buildEmptyData() {
        var labels = buildMonthLabels(12);
        return labels.map(function (label) {
            return { month: label, Jobs: 0, Applications: 0, Hires: 0 };
        });
    }

    function buildChartData(payload) {
        if (!payload || !payload.chart) {
            return buildEmptyData();
        }
        var labels = payload.chart.labels || buildMonthLabels(12);
        var series = payload.chart.series || {};
        var jobs = series.Jobs || [];
        var applications = series.Applications || [];
        var hires = series.Hires || [];
        return labels.map(function (label, idx) {
            return {
                month: label,
                Jobs: jobs[idx] || 0,
                Applications: applications[idx] || 0,
                Hires: hires[idx] || 0
            };
        });
    }

    function updateMetrics(metrics) {
        if (!metrics) {
            return;
        }
        var elements = document.querySelectorAll(".stat-value[data-metric]");
        elements.forEach(function (element) {
            var key = element.getAttribute("data-metric");
            if (Object.prototype.hasOwnProperty.call(metrics, key)) {
                element.textContent = Number(metrics[key] || 0).toLocaleString("en-US");
            }
        });

        var totalApps = Number(metrics.total_applications || 0);
        var bars = document.querySelectorAll("[data-pipeline-bar]");
        bars.forEach(function (bar) {
            var key = bar.getAttribute("data-pipeline-bar");
            var val = Number(metrics[key] || 0);
            var pct = totalApps > 0 ? Math.min(100, Math.round((val / totalApps) * 100)) : 0;
            bar.style.width = pct + "%";
        });
    }

    var palette = getThemePalette();
    var root = am5.Root.new("chartdiv");
    root._logo.dispose();
    root.setThemes([am5themes_Animated.new(root)]);

    var chart = root.container.children.push(
        am5xy.XYChart.new(root, {
            panX: false,
            panY: false,
            layout: root.verticalLayout,
            pinchZoomX: false,
            paddingLeft: 0,
            paddingRight: 8,
            paddingTop: 8,
            paddingBottom: 0
        })
    );

    var cursor = chart.set(
        "cursor",
        am5xy.XYCursor.new(root, {
            behavior: "none"
        })
    );
    cursor.lineY.set("visible", false);
    cursor.lineX.setAll({
        stroke: palette.labelColor,
        strokeOpacity: 0.3,
        strokeDasharray: [3, 3]
    });

    var data = buildEmptyData();

    var xRenderer = am5xy.AxisRendererX.new(root, {
        minGridDistance: 36
    });
    xRenderer.grid.template.setAll({
        visible: false
    });
    xRenderer.labels.template.setAll({
        fill: palette.labelColor,
        fontSize: 12,
        fontFamily: "IBM Plex Mono, monospace",
        paddingTop: 8
    });

    var xAxis = chart.xAxes.push(
        am5xy.CategoryAxis.new(root, {
            categoryField: "month",
            startLocation: 0.2,
            endLocation: 0.8,
            renderer: xRenderer
        })
    );
    xAxis.data.setAll(data);

    var yRenderer = am5xy.AxisRendererY.new(root, {});
    yRenderer.grid.template.setAll({
        stroke: palette.gridColor,
        strokeOpacity: 0.08
    });
    yRenderer.labels.template.setAll({
        fill: palette.labelColor,
        fontSize: 12,
        fontFamily: "IBM Plex Mono, monospace",
        paddingRight: 8
    });

    var yAxis = chart.yAxes.push(
        am5xy.ValueAxis.new(root, {
            min: 0,
            extraMax: 0.12,
            maxPrecision: 0,
            numberFormat: "#",
            renderer: yRenderer
        })
    );

    function createSeries(name, field, color, fillOpacity, strokeWidth) {
        var tooltip = am5.Tooltip.new(root, {
            getFillFromSprite: false,
            pointerOrientation: "horizontal",
            labelText: "{name}: [bold]{valueY.formatNumber('#,###')}[/] ({categoryX})"
        });
        tooltip.get("background").setAll({
            fill: palette.tooltipBg,
            stroke: palette.tooltipBorder,
            strokeWidth: 1
        });
        tooltip.label.setAll({
            fill: palette.tooltipText,
            fontSize: 12,
            fontFamily: "IBM Plex Mono, monospace"
        });

        var series = chart.series.push(
            am5xy.SmoothedXLineSeries.new(root, {
                name: name,
                xAxis: xAxis,
                yAxis: yAxis,
                valueYField: field,
                categoryXField: "month",
                stroke: color,
                fill: color,
                legendValueText: "{valueY}",
                tooltip: tooltip
            })
        );

        series.strokes.template.setAll({
            strokeWidth: strokeWidth
        });

        series.fills.template.setAll({
            fillOpacity: fillOpacity,
            visible: fillOpacity > 0
        });

        series.data.setAll(data);
        series.appear(450);
        return series;
    }

    var seriesApplications = createSeries("Applications", "Applications", palette.accent, 0.1, 2);
    var seriesJobs = createSeries("Jobs", "Jobs", palette.neutral, 0, 1.5);
    var seriesHires = createSeries("Hires", "Hires", palette.positive, 0, 1.5);

    var legend = chart.children.push(
        am5.Legend.new(root, {
            paddingTop: 12,
            x: 0
        })
    );
    legend.labels.template.setAll({
        fill: palette.legendColor,
        fontSize: 12,
        fontFamily: "IBM Plex Sans, sans-serif"
    });
    legend.valueLabels.template.setAll({
        fill: palette.labelColor,
        fontSize: 12,
        fontFamily: "IBM Plex Mono, monospace"
    });
    legend.data.setAll(chart.series.values);

    function syncChartTheme() {
        palette = getThemePalette();
        xRenderer.labels.template.setAll({ fill: palette.labelColor });
        yRenderer.labels.template.setAll({ fill: palette.labelColor });
        yRenderer.grid.template.setAll({ stroke: palette.gridColor, strokeOpacity: 0.08 });
        cursor.lineX.setAll({ stroke: palette.labelColor });
        legend.labels.template.setAll({ fill: palette.legendColor });
        legend.valueLabels.template.setAll({ fill: palette.labelColor });

        seriesApplications.setAll({ stroke: palette.accent, fill: palette.accent });
        seriesJobs.setAll({ stroke: palette.neutral, fill: palette.neutral });
        seriesHires.setAll({ stroke: palette.positive, fill: palette.positive });

        [seriesApplications, seriesJobs, seriesHires].forEach(function (s) {
            var tt = s.get("tooltip");
            if (tt) {
                tt.get("background").setAll({
                    fill: palette.tooltipBg,
                    stroke: palette.tooltipBorder
                });
                tt.label.setAll({ fill: palette.tooltipText });
            }
        });
    }

    window.addEventListener("themeChanged", syncChartTheme);

    function applyData(payload) {
        var chartData = buildChartData(payload);
        xAxis.data.setAll(chartData);
        seriesApplications.data.setAll(chartData);
        seriesJobs.data.setAll(chartData);
        seriesHires.data.setAll(chartData);
    }

    function refreshStats() {
        if (!statsUrl) {
            return;
        }
        fetch(statsUrl, { headers: { "X-Requested-With": "XMLHttpRequest" } })
            .then(function (response) {
                if (!response.ok) {
                    return null;
                }
                return response.json();
            })
            .then(function (payload) {
                if (!payload) {
                    return;
                }
                updateMetrics(payload.metrics);
                applyData(payload);
            })
            .catch(function () {});
    }

    refreshStats();
    setInterval(refreshStats, 30000);
    chart.appear(450, 50);
});
