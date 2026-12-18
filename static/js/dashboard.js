(() => {
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const scoreRing = document.querySelector(".score-ring");
    const scoreNumber = document.querySelector("#scoreNumber");
    const scoreProgress = document.querySelector(".score-progress");
    const circleRadius = 76;
    const circumference = Math.PI * 2 * circleRadius;

    const animateNumber = (element, target, duration = 900) => {
        if (reducedMotion) {
            element.textContent = String(target);
            return;
        }
        const start = performance.now();
        const update = (now) => {
            const elapsed = Math.min((now - start) / duration, 1);
            const eased = 1 - Math.pow(1 - elapsed, 3);
            element.textContent = String(Math.round(target * eased));
            if (elapsed < 1) window.requestAnimationFrame(update);
        };
        window.requestAnimationFrame(update);
    };

    const initializeScore = () => {
        if (!scoreRing || !scoreNumber || !scoreProgress) return;
        if (scoreRing.dataset.score === "") {
            scoreNumber.textContent = "—";
            return;
        }
        const target = Math.min(100, Math.max(0, Number(scoreRing.dataset.score) || 0));
        scoreProgress.style.strokeDasharray = String(circumference);
        scoreProgress.style.strokeDashoffset = String(circumference);
        const animate = () => {
            animateNumber(scoreNumber, target, 1500);
            if (reducedMotion) {
                scoreProgress.style.strokeDashoffset = String(circumference * (1 - target / 100));
                return;
            }
            const start = performance.now();
            const draw = (now) => {
                const progress = Math.min((now - start) / 1500, 1);
                const eased = 1 - Math.pow(1 - progress, 3);
                scoreProgress.style.strokeDashoffset = String(circumference * (1 - (target * eased) / 100));
                if (progress < 1) window.requestAnimationFrame(draw);
            };
            window.requestAnimationFrame(draw);
        };
        if ("IntersectionObserver" in window) {
            const observer = new IntersectionObserver((entries) => {
                if (entries[0].isIntersecting) {
                    animate();
                    observer.disconnect();
                }
            }, { threshold: 0.35 });
            observer.observe(scoreRing);
        } else animate();
    };

    const counters = document.querySelectorAll("[data-count]");
    if ("IntersectionObserver" in window && !reducedMotion) {
        const countObserver = new IntersectionObserver((entries, observer) => {
            entries.forEach((entry) => {
                if (!entry.isIntersecting) return;
                const value = Number(entry.target.dataset.count) || 0;
                animateNumber(entry.target, value, 850);
                observer.unobserve(entry.target);
            });
        }, { threshold: 0.6 });
        counters.forEach((counter) => countObserver.observe(counter));
    } else counters.forEach((counter) => { counter.textContent = counter.dataset.count || "0"; });

    initializeScore();

    const sections = [...document.querySelectorAll("[data-section]")];
    const navLinks = [...document.querySelectorAll("[data-nav]")];
    const progressBar = document.querySelector("#sectionProgress");
    let ticking = false;

    const updateNavigation = () => {
        ticking = false;
        if (!sections.length) return;
        const marker = window.scrollY + Math.min(window.innerHeight * 0.32, 250);
        let activeIndex = 0;
        sections.forEach((section, index) => {
            const sectionTop = section.getBoundingClientRect().top + window.scrollY;
            if (sectionTop <= marker) activeIndex = index;
        });
        navLinks.forEach((link, index) => {
            const isActive = index === activeIndex;
            link.classList.toggle("active", isActive);
            if (isActive) link.setAttribute("aria-current", "location");
            else link.removeAttribute("aria-current");
        });
        if (progressBar) {
            const progress = sections.length > 1 ? (activeIndex / (sections.length - 1)) * 100 : 100;
            progressBar.style.width = `${progress}%`;
        }
    };

    const scheduleNavigation = () => {
        if (ticking) return;
        ticking = true;
        window.requestAnimationFrame(updateNavigation);
    };

    window.addEventListener("scroll", scheduleNavigation, { passive: true });
    window.addEventListener("resize", scheduleNavigation, { passive: true });
    window.addEventListener("load", scheduleNavigation, { once: true });
    updateNavigation();

    document.querySelectorAll(".requirement-card, .project-card, .gap-card").forEach((card) => {
        card.addEventListener("toggle", () => {
            if (card.open) card.scrollIntoView({ behavior: reducedMotion ? "auto" : "smooth", block: "nearest" });
        });
    });
})();
