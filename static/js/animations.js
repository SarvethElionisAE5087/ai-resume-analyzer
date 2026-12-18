(() => {
    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const revealNodes = document.querySelectorAll(".reveal");

    if ("IntersectionObserver" in window && !reduceMotion) {
        const revealObserver = new IntersectionObserver((entries, observer) => {
            entries.forEach((entry) => {
                if (entry.isIntersecting) {
                    entry.target.classList.add("revealed");
                    observer.unobserve(entry.target);
                }
            });
        }, { threshold: 0.12, rootMargin: "0px 0px -5% 0px" });
        revealNodes.forEach((node) => revealObserver.observe(node));
    } else {
        revealNodes.forEach((node) => node.classList.add("revealed"));
    }

    const headline = document.querySelector("[data-stagger-text]");
    if (headline && !reduceMotion) {
        if (!headline.hasAttribute("aria-label")) {
            headline.setAttribute("aria-label", headline.textContent.replace(/\s+/g, " ").trim());
        }
        const walker = document.createTreeWalker(headline, NodeFilter.SHOW_TEXT);
        const textNodes = [];
        let charIndex = 0;
        while (walker.nextNode()) textNodes.push(walker.currentNode);
        textNodes.forEach((textNode) => {
            // Transformed child glyphs are not painted by background-clip:text
            // in Chromium. Keep the gradient phrase as one readable text node.
            if (textNode.parentElement.closest(".gradient-text")) return;
            const fragment = document.createDocumentFragment();
            const chars = typeof Intl.Segmenter === "function"
                ? [...new Intl.Segmenter(undefined, { granularity: "grapheme" }).segment(textNode.nodeValue)].map((part) => part.segment)
                : Array.from(textNode.nodeValue);
            chars.forEach((character) => {
                const span = document.createElement("span");
                span.className = character.trim() ? "stagger-char" : "stagger-space";
                span.style.setProperty("--char-index", charIndex);
                charIndex += 1;
                span.textContent = character === " " ? "\u00a0" : character;
                fragment.append(span);
            });
            textNode.replaceWith(fragment);
        });
    }

    const canvas = document.querySelector(".particle-canvas");
    if (!canvas || reduceMotion) return;
    const context = canvas.getContext("2d", { alpha: true });
    if (!context) return;

    let width = 0;
    let height = 0;
    let frame = 0;
    let particles = [];
    const random = (min, max) => Math.random() * (max - min) + min;

    const resize = () => {
        const ratio = Math.min(window.devicePixelRatio || 1, 1.5);
        width = window.innerWidth;
        height = window.innerHeight;
        canvas.width = Math.round(width * ratio);
        canvas.height = Math.round(height * ratio);
        canvas.style.width = `${width}px`;
        canvas.style.height = `${height}px`;
        context.setTransform(ratio, 0, 0, ratio, 0, 0);
        const count = Math.min(18, Math.max(6, Math.round((width * height) / 90000)));
        particles = Array.from({ length: count }, () => ({
            x: random(0, width), y: random(0, height),
            radius: random(0.5, 1.5), speed: random(0.08, 0.28),
            alpha: random(0.12, 0.42), phase: random(0, Math.PI * 2)
        }));
    };

    const draw = (time) => {
        context.clearRect(0, 0, width, height);
        particles.forEach((particle) => {
            particle.y -= particle.speed;
            particle.x += Math.sin(time * 0.0003 + particle.phase) * 0.12;
            if (particle.y < -3) {
                particle.y = height + 3;
                particle.x = random(0, width);
            }
            const pulse = 0.72 + Math.sin(time * 0.001 + particle.phase) * 0.28;
            context.beginPath();
            context.fillStyle = `rgba(157, 190, 255, ${particle.alpha * pulse})`;
            context.arc(particle.x, particle.y, particle.radius, 0, Math.PI * 2);
            context.fill();
        });
        if (!document.hidden) frame = window.requestAnimationFrame(draw);
    };

    resize();
    frame = window.requestAnimationFrame(draw);
    window.addEventListener("resize", resize, { passive: true });
    document.addEventListener("visibilitychange", () => {
        if (document.hidden) window.cancelAnimationFrame(frame);
        else frame = window.requestAnimationFrame(draw);
    });
})();
