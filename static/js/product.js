(() => {
    const menu = document.querySelector('.mobile-menu');
    menu?.addEventListener('click', () => {
        const expanded = menu.getAttribute('aria-expanded') !== 'true';
        menu.setAttribute('aria-expanded', String(expanded));
        document.querySelector('#primary-navigation').classList.toggle('menu-open', expanded);
    });
    document.addEventListener('keydown', event => {
        if (event.key === 'Escape' && menu?.getAttribute('aria-expanded') === 'true') {
            menu.click();
            menu.focus();
        }
    });
    document.querySelectorAll('form[data-confirm]').forEach(form => {
        form.addEventListener('submit', event => {
            if (!window.confirm(form.dataset.confirm)) event.preventDefault();
        });
    });
    const filter = document.querySelector('#requirementFilter');
    filter?.addEventListener('change', () => {
        let shown = 0;
        document.querySelectorAll('.requirement-card').forEach(card => {
            card.hidden = Boolean(filter.value && card.dataset.status !== filter.value);
            if (!card.hidden) shown++;
        });
        document.querySelector('#filterCount').textContent = `${shown} requirements shown`;
    });
    document.querySelectorAll('[data-print]').forEach(button => button.addEventListener('click', () => window.print()));
    // Checklist progress is session-only: no private report text is written to browser storage.
    document.querySelectorAll('.improvement-checklist').forEach(list => {
        list.addEventListener('change', () => {
            const total = list.querySelectorAll('input').length;
            const checked = list.querySelectorAll('input:checked').length;
            list.querySelector('[role="status"]').textContent = `${checked} of ${total} actions checked for this visit`;
        });
    });
})();
