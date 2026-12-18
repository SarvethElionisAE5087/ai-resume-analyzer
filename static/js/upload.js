(() => {
    const form = document.querySelector("#analyzerForm");
    if (!form) return;

    const fileInput = document.querySelector("#resume");
    const dropZone = document.querySelector("#dropZone");
    const selectedFile = document.querySelector("#selectedFile");
    const fileError = document.querySelector("#fileError");
    const uploadMain = document.querySelector("#uploadMain");
    const uploadSub = document.querySelector("#uploadSub");
    const uploadIcon = document.querySelector("#uploadIcon");
    const description = document.querySelector("#job_description");
    const descriptionWrap = document.querySelector("#descriptionWrap");
    const charCount = document.querySelector("#charCount");
    const analyzeButton = document.querySelector("#analyzeButton");
    const overlay = document.querySelector("#analysisOverlay");
    const maxBytes = 10 * 1024 * 1024;
    const originalUploadCopy = {
        title: uploadMain.textContent,
        icon: uploadIcon.textContent
    };
    const restoreBrowseCopy = () => {
        uploadSub.replaceChildren(document.createTextNode("or "));
        const browse = document.createElement("span");
        browse.textContent = "browse from your computer";
        uploadSub.append(browse);
    };

    const formatSize = (bytes) => {
        if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
        return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
    };

    const setError = (message) => {
        fileError.textContent = message;
        selectedFile.classList.toggle("file-error", Boolean(message));
        dropZone.classList.toggle("invalid-file", Boolean(message));
    };

    const resetUpload = () => {
        document.querySelector("#removeFile").hidden = true;
        selectedFile.replaceChildren();
        selectedFile.classList.remove("file-error");
        dropZone.classList.remove("has-file", "invalid-file");
        uploadMain.textContent = originalUploadCopy.title;
        restoreBrowseCopy();
        uploadIcon.textContent = originalUploadCopy.icon;
        setError("");
    };

    const showFile = (file) => {
        if (!file) {
            resetUpload();
            refreshReadyState();
            return false;
        }
        const isPdf = file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf");
        if (!isPdf) {
            fileInput.value = "";
            resetUpload();
            setError("Please choose a PDF file.");
            refreshReadyState();
            return false;
        }
        if (file.size > maxBytes) {
            fileInput.value = "";
            resetUpload();
            setError("That PDF is over 10 MB. Choose a smaller file to continue.");
            refreshReadyState();
            return false;
        }

        setError("");
        document.querySelector("#removeFile").hidden = false;
        dropZone.classList.add("has-file");
        uploadMain.textContent = "Resume uploaded";
        uploadSub.textContent = "Ready for analysis";
        uploadIcon.textContent = "✓";
        selectedFile.replaceChildren();

        const check = document.createElement("span");
        check.className = "file-check";
        check.textContent = "✓";
        const fileName = document.createElement("strong");
        fileName.className = "selected-file-name";
        fileName.textContent = file.name;
        const fileSize = document.createElement("small");
        fileSize.textContent = formatSize(file.size);
        selectedFile.append(check, fileName, fileSize);
        refreshReadyState();
        return true;
    };

    const refreshReadyState = () => {
        const file = fileInput.files && fileInput.files[0];
        const fileReady = Boolean(file && file.size <= maxBytes && file.name.toLowerCase().endsWith(".pdf"));
        const descriptionReady = Boolean(description.value.trim());
        analyzeButton.disabled = !(fileReady && descriptionReady);
        form.classList.toggle("form-ready", !analyzeButton.disabled);
    };

    fileInput.addEventListener("change", () => showFile(fileInput.files[0]));
    description.addEventListener("input", () => {
        charCount.textContent = description.value.length.toLocaleString();
        description.style.height = "auto";
        description.style.height = `${Math.min(description.scrollHeight, 480)}px`;
        descriptionWrap.classList.toggle("long-description", description.value.length > 480);
        refreshReadyState();
    });

    let dragDepth = 0;
    dropZone.addEventListener("dragenter", (event) => {
        event.preventDefault();
        dragDepth += 1;
        dropZone.classList.add("dragging");
        uploadMain.textContent = "Drop to analyze";
        uploadSub.textContent = "ASTRA is ready for your PDF";
        uploadIcon.textContent = "✦";
    });
    dropZone.addEventListener("dragover", (event) => event.preventDefault());
    dropZone.addEventListener("dragleave", (event) => {
        event.preventDefault();
        dragDepth = Math.max(0, dragDepth - 1);
        if (dragDepth === 0) {
            dropZone.classList.remove("dragging");
            const currentFile = fileInput.files && fileInput.files[0];
            if (currentFile) showFile(currentFile);
            else {
                uploadMain.textContent = originalUploadCopy.title;
                restoreBrowseCopy();
                uploadIcon.textContent = originalUploadCopy.icon;
            }
        }
    });
    dropZone.addEventListener("drop", (event) => {
        event.preventDefault();
        dragDepth = 0;
        dropZone.classList.remove("dragging");
        const file = event.dataTransfer.files[0];
        if (!file) return;
        try {
            const transfer = new DataTransfer();
            transfer.items.add(file);
            fileInput.files = transfer.files;
        } catch (_error) {
            setError("Your browser could not attach that file. Please browse to select it.");
            return;
        }
        showFile(file);
    });

    document.querySelector("#clearButton").addEventListener("click", () => {
        description.value = "";
        description.dispatchEvent(new Event("input", { bubbles: true }));
        description.focus();
    });

    document.querySelector("#exampleButton").addEventListener("click", () => {
        document.querySelector("#jobTitle").value = "Backend Software Engineer";
        document.querySelector("#company").value = "Example company";
        description.value = `Backend Software Engineer\n\nWe are looking for an engineer to build and maintain reliable web services. You will work with product and design teams to develop REST APIs, write clear and maintainable Python code, and improve application performance.\n\nQualifications\n• Experience with Python and a backend framework such as Flask or Django\n• Familiarity with REST API design and SQL databases\n• Comfort using Git and collaborating through code review\n• Strong problem-solving and communication skills\n• Experience building projects that demonstrate practical implementation`;
        description.dispatchEvent(new Event("input", { bubbles: true }));
        description.focus();
    });

    const startAnalysisAnimation = () => {
        if (!overlay) return;
        overlay.hidden = false;
        document.body.classList.add("analysis-in-progress");
        form.setAttribute("aria-busy", "true");
    };
    document.querySelector("#removeFile").addEventListener("click", () => {
        fileInput.value = "";
        resetUpload();
        refreshReadyState();
        fileInput.focus();
    });
    let submitting = false;
    form.addEventListener("submit", (event) => {
        if (submitting) { event.preventDefault(); return; }
        if (form.dataset.authenticated !== "true") {
            event.preventDefault();
            window.location.assign("/login?next=/analyze");
            return;
        }
        const selected = fileInput.files && fileInput.files[0];
        if (!selected || !selected.name.toLowerCase().endsWith(".pdf") || selected.size > maxBytes || !description.value.trim()) {
            event.preventDefault();
            if (!selected) setError("Choose a PDF resume to continue.");
            else if (selected.size > maxBytes) setError("That PDF is over 10 MB. Choose a smaller file to continue.");
            else if (!description.value.trim()) description.focus();
            refreshReadyState();
            return;
        }
        submitting = true;
        analyzeButton.classList.add("analyzing");
        analyzeButton.disabled = true;
        startAnalysisAnimation();
    });

    window.addEventListener("pageshow", event => {
        if (event.persisted) {
            submitting = false;
            overlay.hidden = true;
            form.removeAttribute("aria-busy");
            document.body.classList.remove("analysis-in-progress");
            analyzeButton.classList.remove("analyzing");
            refreshReadyState();
        }
    });
    description.addEventListener("focus", () => descriptionWrap.classList.add("focused"));
    description.addEventListener("blur", () => descriptionWrap.classList.remove("focused"));
    charCount.textContent = description.value.length.toLocaleString();
    refreshReadyState();
})();
