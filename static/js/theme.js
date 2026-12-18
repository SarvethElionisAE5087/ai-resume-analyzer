(() => {
    const button = document.querySelector("#themeToggle");
    let theme = "dark";
    try {
        theme = localStorage.getItem("astra-theme") || "dark";
    } catch (_error) {
        // Theme selection still works for the current page when storage is blocked.
    }

    const applyTheme = (nextTheme) => {
        theme = nextTheme === "light" ? "light" : "dark";
        document.body.dataset.theme = theme;
        if (!button) return;
        button.textContent = theme === "dark" ? "Light" : "Dark";
        button.setAttribute("aria-label", `Switch to ${theme === "dark" ? "light" : "dark"} theme`);
        button.setAttribute("aria-pressed", String(theme === "light"));
    };

    applyTheme(theme);
    if (button) button.addEventListener("click", () => {
        const nextTheme = theme === "dark" ? "light" : "dark";
        applyTheme(nextTheme);
        try { localStorage.setItem("astra-theme", theme); } catch (_error) { /* Keep the in-page choice. */ }
    });
})();
