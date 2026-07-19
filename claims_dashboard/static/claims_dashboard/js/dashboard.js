(function () {
    "use strict";

    const dataNode = document.getElementById("dashboard-chart-data");
    if (!dataNode || typeof ApexCharts === "undefined") {
        return;
    }

    const data = JSON.parse(dataNode.textContent);
    const colors = {
        primary: "#405189",
        success: "#0ab39c",
        warning: "#f7b84b",
        danger: "#f06548",
        info: "#299cdb",
        violet: "#6f42c1",
        muted: "#ced4da",
    };
    const palette = [colors.primary, colors.success, colors.warning, colors.danger, colors.info, colors.violet, "#2a9d8f", "#e76f51", "#577590", "#90be6d"];
    const numberFormatter = new Intl.NumberFormat("fa-IR", { maximumFractionDigits: 0 });
    const persianDigits = ["۰", "۱", "۲", "۳", "۴", "۵", "۶", "۷", "۸", "۹"];

    function numeric(value) {
        return Number(value || 0);
    }

    function formatNumber(value) {
        return numberFormatter.format(numeric(value)).replace(/٬/g, ",");
    }

    function localizeDigits(value) {
        return String(value).replace(/\d/g, function (digit) {
            return persianDigits[Number(digit)];
        });
    }

    function render(selector, options) {
        const element = document.querySelector(selector);
        if (!element) {
            return;
        }
        const defaults = {
            chart: {
                fontFamily: "inherit",
                toolbar: { show: false },
                animations: { enabled: true, speed: 350 },
            },
            dataLabels: { enabled: false },
            noData: { text: "داده‌ای برای نمایش وجود ندارد", align: "center", verticalAlign: "middle" },
            legend: { position: "bottom", horizontalAlign: "center" },
            tooltip: { y: { formatter: formatNumber } },
        };
        const merged = Object.assign({}, defaults, options);
        merged.chart = Object.assign({}, defaults.chart, options.chart || {});
        if (Array.isArray(merged.labels)) {
            merged.labels = merged.labels.map(localizeDigits);
        }
        if (merged.xaxis && Array.isArray(merged.xaxis.categories)) {
            merged.xaxis = Object.assign({}, merged.xaxis, {
                categories: merged.xaxis.categories.map(localizeDigits),
            });
        }
        new ApexCharts(element, merged).render();
    }

    render("#status-distribution-chart", {
        chart: { type: "bar", height: 360 },
        series: [{ name: "پرونده", data: data.status.values.map(numeric) }],
        colors: palette,
        plotOptions: { bar: { horizontal: true, distributed: true, borderRadius: 3, barHeight: "66%" } },
        xaxis: { categories: data.status.categories, labels: { formatter: formatNumber } },
        legend: { show: false },
    });

    render("#document-coverage-chart", {
        chart: { type: "bar", height: 360, stacked: true },
        series: [
            { name: "موجود", data: data.documents.present.map(numeric) },
            { name: "فاقد مدرک", data: data.documents.missing.map(numeric) },
        ],
        colors: [colors.success, colors.muted],
        plotOptions: { bar: { horizontal: true, borderRadius: 3, barHeight: "58%" } },
        xaxis: { categories: data.documents.categories, labels: { formatter: formatNumber } },
    });

    const allocationChartHeight = Math.max(310, data.allocations.categories.length * 16 + 90);

    render("#allocation-claims-chart", {
        chart: { type: "bar", height: allocationChartHeight },
        series: [{ name: "تعداد پرونده", data: data.allocations.claims.map(numeric) }],
        colors: [colors.info],
        plotOptions: { bar: { horizontal: true, borderRadius: 3, barHeight: "52%" } },
        xaxis: { categories: data.allocations.categories, labels: { formatter: formatNumber } },
        yaxis: { labels: { maxWidth: 110, style: { fontSize: "10px" } } },
        legend: { show: false },
    });

    render("#allocation-area-chart", {
        chart: { type: "bar", height: allocationChartHeight },
        series: [{ name: "مساحت (متر مربع)", data: data.allocations.area.map(numeric) }],
        colors: [colors.success],
        plotOptions: { bar: { horizontal: true, borderRadius: 3, barHeight: "52%" } },
        xaxis: { categories: data.allocations.categories, labels: { formatter: formatNumber } },
        yaxis: { labels: { maxWidth: 110, style: { fontSize: "10px" } } },
        legend: { show: false },
    });

    render("#allocation-evidence-chart", {
        chart: { type: "bar", height: 430, stacked: true },
        series: data.allocation_evidence.series.map(function (series) {
            return { name: series.name, data: series.values.map(numeric) };
        }),
        colors: [colors.primary, colors.info, colors.warning, colors.success],
        plotOptions: { bar: { horizontal: false, borderRadius: 2, columnWidth: "68%" } },
        xaxis: {
            categories: data.allocation_evidence.categories,
            labels: { rotate: -45, hideOverlappingLabels: false, trim: false },
        },
        yaxis: { labels: { formatter: formatNumber }, title: { text: "تعداد مدرک" } },
        tooltip: { shared: true, intersect: false, y: { formatter: formatNumber } },
    });

    render("#payment-accounts-chart", {
        chart: { type: "line", height: 430 },
        series: [
            { name: "مبلغ پرداختی", type: "column", data: data.payment_accounts.totals.map(numeric) },
            { name: "تعداد پرداخت", type: "line", data: data.payment_accounts.counts.map(numeric) },
        ],
        colors: [colors.primary, colors.warning],
        stroke: { width: [0, 3], curve: "smooth" },
        plotOptions: { bar: { columnWidth: "58%", borderRadius: 3 } },
        xaxis: {
            categories: data.payment_accounts.categories,
            labels: { rotate: -35, hideOverlappingLabels: false, trim: true },
        },
        yaxis: [
            { labels: { formatter: formatNumber }, title: { text: "تومان" } },
            { opposite: true, labels: { formatter: formatNumber }, title: { text: "تعداد" } },
        ],
        tooltip: { shared: true, intersect: false, y: { formatter: formatNumber } },
    });

    render("#payment-timeline-chart", {
        chart: { type: "line", height: 380 },
        series: [
            { name: "مبلغ پرداختی", type: "column", data: data.payments.totals.map(numeric) },
            { name: "تعداد پرداخت", type: "line", data: data.payments.counts.map(numeric) },
        ],
        colors: [colors.primary, colors.warning],
        stroke: { width: [0, 3], curve: "smooth" },
        plotOptions: { bar: { columnWidth: "58%", borderRadius: 2 } },
        xaxis: { categories: data.payments.categories, labels: { rotate: -45, hideOverlappingLabels: true } },
        yaxis: [
            { labels: { formatter: formatNumber }, title: { text: "تومان" } },
            { opposite: true, labels: { formatter: formatNumber }, title: { text: "تعداد" } },
        ],
    });

    render("#financial-reconciliation-chart", {
        chart: { type: "bar", height: 380 },
        series: [
            { name: "قیمت مورد انتظار", data: data.financial.expected.map(numeric) },
            { name: "پرداختی", data: data.financial.paid.map(numeric) },
            { name: "مانده بدهی", data: data.financial.debt.map(numeric) },
        ],
        colors: [colors.primary, colors.success, colors.danger],
        plotOptions: { bar: { horizontal: true, borderRadius: 2, barHeight: "72%" } },
        xaxis: { categories: data.financial.categories, labels: { formatter: formatNumber } },
    });

    render("#document-combinations-chart", {
        chart: { type: "donut", height: 330 },
        series: data.combinations.values.map(numeric),
        labels: data.combinations.categories,
        colors: palette,
        plotOptions: { pie: { donut: { size: "58%", labels: { show: true, total: { show: true, label: "کل", formatter: function (chart) { return formatNumber(chart.globals.seriesTotals.reduce(function (sum, value) { return sum + value; }, 0)); } } } } } },
    });

    render("#deed-chain-chart", {
        chart: { type: "donut", height: 320 },
        series: data.deed_chain.values.map(numeric),
        labels: data.deed_chain.categories,
        colors: [colors.muted, colors.success, colors.warning, colors.danger],
        plotOptions: { pie: { donut: { size: "58%", labels: { show: true, total: { show: true, label: "اسناد ثبتی", formatter: function (chart) { return formatNumber(chart.globals.seriesTotals.reduce(function (sum, value) { return sum + value; }, 0)); } } } } } },
    });

    render("#attachment-coverage-chart", {
        chart: { type: "bar", height: 320, stacked: true },
        series: [
            { name: "دارای پیوست", data: data.attachments.present.map(numeric) },
            { name: "فاقد پیوست", data: data.attachments.missing.map(numeric) },
        ],
        colors: [colors.info, colors.muted],
        plotOptions: { bar: { horizontal: true, borderRadius: 3, barHeight: "58%" } },
        xaxis: { categories: data.attachments.categories, labels: { formatter: formatNumber } },
    });

    render("#member-profile-chart", {
        chart: { type: "bar", height: 320 },
        series: [{ name: "تعداد", data: data.member_profile.values.map(numeric) }],
        colors: [colors.primary, colors.info, colors.warning],
        plotOptions: { bar: { horizontal: false, distributed: true, borderRadius: 4, columnWidth: "52%" } },
        xaxis: { categories: data.member_profile.categories },
        yaxis: { labels: { formatter: formatNumber } },
        legend: { show: false },
    });

    const cityMapElement = document.querySelector("#poa-city-map");
    if (cityMapElement && data.poa_cities) {
        if (typeof jsVectorMap === "undefined") {
            cityMapElement.innerHTML = '<div class="d-flex h-100 align-items-center justify-content-center text-muted">نقشه در دسترس نیست</div>';
        } else if (!data.poa_cities.markers.length) {
            cityMapElement.innerHTML = '<div class="d-flex h-100 align-items-center justify-content-center text-muted">داده شهری برای نمایش وجود ندارد</div>';
        } else {
            const cityMarkers = data.poa_cities.markers.map(function (marker) {
                return {
                    name: marker.name + ": " + formatNumber(marker.count) + " وکالتنامه",
                    coords: marker.coords,
                    style: {
                        initial: {
                            r: Math.min(15, 5 + Math.sqrt(numeric(marker.count)) * 2),
                        },
                    },
                };
            });

            new jsVectorMap({
                map: "world_merc",
                selector: "#poa-city-map",
                backgroundColor: "transparent",
                focusOn: { region: "IR", animate: false },
                selectedRegions: ["IR"],
                regionsSelectable: false,
                zoomOnScroll: false,
                zoomButtons: true,
                showTooltip: true,
                markers: cityMarkers,
                regionStyle: {
                    initial: {
                        fill: "#e9ebec",
                        fillOpacity: 1,
                        stroke: "#ffffff",
                        strokeWidth: 0.6,
                    },
                    hover: { fill: "#d6dae0", cursor: "default" },
                    selected: { fill: colors.primary },
                    selectedHover: { fill: colors.primary },
                },
                markerStyle: {
                    initial: {
                        fill: colors.danger,
                        fillOpacity: 0.92,
                        stroke: "#ffffff",
                        strokeWidth: 3,
                        strokeOpacity: 0.7,
                    },
                    hover: { fill: colors.warning, cursor: "pointer" },
                },
                onRegionTooltipShow: function (_event, tooltip, code) {
                    if (code === "IR") {
                        tooltip.text("ایران");
                    }
                },
            });
        }
    }
})();
