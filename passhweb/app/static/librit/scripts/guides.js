// Guides: one at a time, commands of the user's system, copy buttons
$(function() {
    var page = $('#guides');

    function system(os) {
        page.removeClass('windows unix').addClass(os);
        page.find('[data-os]').each(function() {
            var on = $(this).data('os') === os;
            $(this).attr('aria-pressed', on);
        });
    }
    var saved = null;
    try { saved = localStorage.getItem('guides-os'); } catch (e) {}
    if (saved !== 'windows' && saved !== 'unix') {
        saved = /Windows/.test(navigator.userAgent) ? 'windows' : 'unix';
    }
    system(saved);
    page.on('click', '[data-os]', function() {
        system($(this).data('os'));
        try { localStorage.setItem('guides-os', $(this).data('os')); } catch (e) {}
    });

    $('#target').on('change', function() {
        this.form.action = '/guides' + location.hash;
        this.form.submit();
    });

    page.on('click', '.copy', function() {
        var button = $(this), pre = button.prev('pre')[0];
        function done() {
            button.text('Copied');
            setTimeout(function() { button.text('Copy'); }, 1500);
        }
        function select() {
            // No clipboard (plain HTTP, old browser): the text is selected
            var range = document.createRange();
            range.selectNodeContents(pre);
            var selection = window.getSelection();
            selection.removeAllRanges();
            selection.addRange(range);
            if (document.execCommand('copy')) { done(); }
        }
        if (navigator.clipboard) {
            navigator.clipboard.writeText(pre.textContent).then(done, select);
        } else {
            select();
        }
    });
    // The menu has the links of the two pages
    var guides = page.find('article');
    function show() {
        var asked = guides.filter(function() { return this.id === location.hash.slice(1); });
        asked = (asked.length ? asked : guides).first();
        guides.removeClass('shown');
        asked.addClass('shown');
        page.find('.menu a').removeAttr('aria-current').filter(function() {
            return this.pathname === location.pathname && this.hash === '#' + asked.attr('id');
        }).attr('aria-current', 'true');
    }
    if (guides.length) {
        page.addClass('one');
        // The server chosen stays the same from one guide to the other
        page.find('.menu a').each(function() {
            if (this.pathname === location.pathname) { this.search = location.search; }
        });
        $(window).on('hashchange', function() {
            show();
            // After the browser went to the guide: the choices above it too
            setTimeout(function() { page.find('.read')[0].scrollIntoView(); }, 0);
        });
        show();
    }
});
