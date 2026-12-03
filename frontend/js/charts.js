// Global Chart defaults for Agricultural Tradition theme
Chart.defaults.color = '#b5ae98';
Chart.defaults.font.family = "'Plus Jakarta Sans', 'Inter', sans-serif";
Chart.defaults.plugins.tooltip.backgroundColor = 'rgba(21, 28, 20, 0.94)';
Chart.defaults.plugins.tooltip.titleColor = '#f4ede0';
Chart.defaults.plugins.tooltip.bodyColor = '#f4ede0';
Chart.defaults.plugins.tooltip.borderColor = 'rgba(218, 190, 136, 0.25)';
Chart.defaults.plugins.tooltip.borderWidth = 1;
Chart.defaults.scale.grid.color = 'rgba(218, 190, 136, 0.08)';

let envChartInstance = null;
let soilChartInstance = null;

function initCharts() {
    const ctxEnv = document.getElementById('envChart').getContext('2d');
    const ctxSoil = document.getElementById('soilChart').getContext('2d');

    envChartInstance = new Chart(ctxEnv, {
        type: 'line',
        data: {
            labels: [],
            datasets: [
                {
                    label: 'Temperature (°C)',
                    data: [],
                    borderColor: '#db694c',
                    backgroundColor: 'rgba(219, 105, 76, 0.14)',
                    borderWidth: 2,
                    tension: 0.4,
                    fill: true,
                    yAxisID: 'y'
                },
                {
                    label: 'Humidity (%)',
                    data: [],
                    borderColor: '#5ca4b5',
                    backgroundColor: 'rgba(92, 164, 181, 0.14)',
                    borderWidth: 2,
                    tension: 0.4,
                    fill: true,
                    yAxisID: 'y1'
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            interaction: { mode: 'index', intersect: false },
            scales: {
                x: { display: true },
                y: { type: 'linear', display: true, position: 'left' },
                y1: { type: 'linear', display: true, position: 'right', grid: { drawOnChartArea: false } }
            }
        }
    });

    soilChartInstance = new Chart(ctxSoil, {
        type: 'line',
        data: {
            labels: [],
            datasets: [
                {
                    label: 'Soil Moisture (%)',
                    data: [],
                    borderColor: '#74b858',
                    backgroundColor: 'rgba(116, 184, 88, 0.16)',
                    borderWidth: 2,
                    tension: 0.4,
                    fill: true
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: {
                x: { display: true },
                y: { display: true, min: 0, max: 100 }
            }
        }
    });
}

function updateCharts(historyData) {
    if (!envChartInstance || !soilChartInstance) return;

    // historyData comes sorted from oldest to newest (we reversed it in backend)
    const labels = historyData.map(d => {
        const date = new Date(d.timestamp);
        return `${date.getHours().toString().padStart(2,'0')}:${date.getMinutes().toString().padStart(2,'0')}`;
    });
    
    const temps = historyData.map(d => d.temperature);
    const hums = historyData.map(d => d.humidity);
    const soils = historyData.map(d => d.soil_moisture);

    envChartInstance.data.labels = labels;
    envChartInstance.data.datasets[0].data = temps;
    envChartInstance.data.datasets[1].data = hums;
    envChartInstance.update('none'); // Update without animation for smooth polling

    soilChartInstance.data.labels = labels;
    soilChartInstance.data.datasets[0].data = soils;
    soilChartInstance.update('none');
}

// Export functions to global scope
window.initCharts = initCharts;
window.updateCharts = updateCharts;
