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
    const numberFormatter = new Intl.NumberFormat("fa-IR");

    function numeric(value) {
        return Number(value || 0);
    }

    function formatNumber(value) {
        return numberFormatter.format(numeric(value));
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

    render("#allocation-claims-chart", {
        chart: { type: "bar", height: 390 },
        series: [{ name: "تعداد پرونده", data: data.allocations.claims.map(numeric) }],
        colors: [colors.info],
        plotOptions: { bar: { horizontal: true, borderRadius: 3, barHeight: "62%" } },
        xaxis: { categories: data.allocations.categories, labels: { formatter: formatNumber } },
        legend: { show: false },
    });

    render("#allocation-area-chart", {
        chart: { type: "bar", height: 390 },
        series: [{ name: "مساحت (متر مربع)", data: data.allocations.area.map(numeric) }],
        colors: [colors.success],
        plotOptions: { bar: { horizontal: true, borderRadius: 3, barHeight: "62%" } },
        xaxis: { categories: data.allocations.categories, labels: { formatter: formatNumber } },
        legend: { show: false },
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
        chart: { type: "donut", height: 350 },
        series: data.combinations.values.map(numeric),
        labels: data.combinations.categories,
        colors: palette,
        plotOptions: { pie: { donut: { size: "58%", labels: { show: true, total: { show: true, label: "کل", formatter: function (chart) { return formatNumber(chart.globals.seriesTotals.reduce(function (sum, value) { return sum + value; }, 0)); } } } } } },
    });

    render("#deed-chain-chart", {
        chart: { type: "donut", height: 350 },
        series: data.deed_chain.values.map(numeric),
        labels: data.deed_chain.categories,
        colors: [colors.muted, colors.success, colors.warning, colors.danger],
        plotOptions: { pie: { donut: { size: "58%", labels: { show: true, total: { show: true, label: "اسناد ثبتی", formatter: function (chart) { return formatNumber(chart.globals.seriesTotals.reduce(function (sum, value) { return sum + value; }, 0)); } } } } } },
    });

    render("#attachment-coverage-chart", {
        chart: { type: "bar", height: 360, stacked: true },
        series: [
            { name: "دارای پیوست", data: data.attachments.present.map(numeric) },
            { name: "فاقد پیوست", data: data.attachments.missing.map(numeric) },
        ],
        colors: [colors.info, colors.muted],
        plotOptions: { bar: { horizontal: true, borderRadius: 3, barHeight: "58%" } },
        xaxis: { categories: data.attachments.categories, labels: { formatter: formatNumber } },
    });

    render("#member-profile-chart", {
        chart: { type: "bar", height: 360 },
        series: [{ name: "تعداد", data: data.member_profile.values.map(numeric) }],
        colors: [colors.primary, colors.info, colors.warning],
        plotOptions: { bar: { horizontal: false, distributed: true, borderRadius: 4, columnWidth: "52%" } },
        xaxis: { categories: data.member_profile.categories },
        yaxis: { labels: { formatter: formatNumber } },
        legend: { show: false },
    });
})();
