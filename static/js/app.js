(() => {
    const compareButton = document.querySelector("#compareSelected");
    if (!compareButton) return;

    const checkboxes = [...document.querySelectorAll(".history-checkbox")];
    const previousId = document.querySelector("#previousAnalysisId");
    const currentId = document.querySelector("#currentAnalysisId");
    const form = compareButton.closest("form");

    const syncSelection = () => {
        const selected = checkboxes.filter((checkbox) => checkbox.checked).map((checkbox) => checkbox.value);
        compareButton.disabled = selected.length !== 2;
        compareButton.textContent = selected.length === 0
            ? "Choose two analyses"
            : selected.length === 1
                ? "Choose one more analysis"
                : "Compare selected reports";
        if (selected.length === 2) {
            previousId.value = selected[0];
            currentId.value = selected[1];
        }
    };

    checkboxes.forEach((checkbox) => checkbox.addEventListener("change", () => {
        const selected = checkboxes.filter((item) => item.checked);
        if (selected.length > 2) selected[0].checked = false;
        syncSelection();
    }));

    compareButton.addEventListener("click", () => {
        if (compareButton.disabled) return;
        form.requestSubmit();
    });
    syncSelection();
})();
