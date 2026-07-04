const clock = document.getElementById("systemClock");

function renderClock() {
  const now = new Date();
  clock.textContent = new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(now).replaceAll("/", "-");
}

document.getElementById("logoutBtn").addEventListener("click", async () => {
  await fetch("/api/core/logout", { method: "POST" });
  window.location.href = "/login";
});

renderClock();
setInterval(renderClock, 1000);
