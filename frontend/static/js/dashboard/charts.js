function drawAllCharts() {
  const low = Math.min(...jointMetadata.map((joint) => joint.min));
  const high = Math.max(...jointMetadata.map((joint) => joint.max));
  drawChart(
    "positionChart",
    positionData,
    simulatedPositionData,
    targetData,
    low,
    high,
  );
  drawChart(
    "errorChart",
    errorData,
    simulatedErrorData,
    null,
    low - high,
    high - low,
  );
  drawChart("pwmChart", pwmData, simulatedPwmData, null, -255, 255);
}

function drawChart(canvasId, real, simulated, targets, minY, maxY) {
  const canvas = document.getElementById(canvasId);
  const rect = canvas.getBoundingClientRect();
  if (rect.width < 60 || rect.height < 50) return;
  const dpr = window.devicePixelRatio || 1;
  canvas.width = rect.width * dpr;
  canvas.height = rect.height * dpr;
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  const width = rect.width;
  const height = rect.height;
  ctx.fillStyle = "#0c1016";
  ctx.fillRect(0, 0, width, height);
  ctx.font = "10px Consolas";
  for (let index = 0; index <= 5; index++) {
    const y = 20 + ((height - 40) / 5) * index;
    const x = 45 + ((width - 55) / 5) * index;
    ctx.strokeStyle = "#202933";
    ctx.beginPath();
    ctx.moveTo(45, y);
    ctx.lineTo(width - 10, y);
    ctx.moveTo(x, 20);
    ctx.lineTo(x, height - 20);
    ctx.stroke();
    ctx.fillStyle = "#687584";
    ctx.fillText((maxY - ((maxY - minY) / 5) * index).toFixed(0), 4, y + 3);
  }
  const current = timeData.at(-1) || 0;
  const minTime = Math.max(0, current - GRAPH_TIME_WINDOW);
  for (let index = 0; index <= 5; index++) {
    ctx.textAlign = index === 5 ? "right" : "left";
    ctx.fillText(
      `${(minTime + (index * GRAPH_TIME_WINDOW) / 5).toFixed(0)}s`,
      45 + (index * (width - 55)) / 5,
      height - 5,
    );
  }
  ctx.textAlign = "left";
  function drawLine(values, dash, lineWidth, color, times = timeData) {
    if (values.length < 2) return;
    ctx.save();
    ctx.beginPath();
    ctx.rect(45, 20, width - 55, height - 40);
    ctx.clip();
    ctx.strokeStyle = color;
    ctx.lineWidth = lineWidth;
    ctx.setLineDash(dash);
    ctx.beginPath();
    let connectedLine = false;
    values.forEach((value, index) => {
      if (!Number.isFinite(value) || times[index] < minTime) {
        connectedLine = false;
        return;
      }
      const x =
        45 + ((times[index] - minTime) / GRAPH_TIME_WINDOW) * (width - 55);
      const y = height - 20 - ((value - minY) / (maxY - minY)) * (height - 40);
      if (connectedLine) ctx.lineTo(x, y);
      else ctx.moveTo(x, y);
      connectedLine = true;
    });
    ctx.stroke();
    ctx.restore();
  }
  jointMetadata.forEach((joint, index) => {
    if (!motorChartEnabled[index]) return;
    const color = motorColor(index);
    drawLine(real[index], [], 2, color, realTimeData);
    if (showSimulated) drawLine(simulated[index], [8, 4], 2, color);
    if (targets) drawLine(targets[index], [2, 4], 1, color);
    ctx.fillStyle = color;
    ctx.fillText(`M${index + 1}`, 55 + index * 48, 11);
  });
}
