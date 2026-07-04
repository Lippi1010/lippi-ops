const form = document.getElementById("loginForm");
const errorBox = document.getElementById("loginError");

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  errorBox.textContent = "";
  const button = form.querySelector("button");
  button.disabled = true;
  button.textContent = "正在登录...";
  try {
    const payload = Object.fromEntries(new FormData(form).entries());
    const response = await fetch("/api/core/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "登录失败");
    window.location.href = "/";
  } catch (error) {
    errorBox.textContent = error.message;
    button.disabled = false;
    button.textContent = "进入 Lippi Ops";
  }
});
