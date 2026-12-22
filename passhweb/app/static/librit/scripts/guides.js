// Guides: commands of the user's system, copy buttons
$(function() {
    var page = $('#guides');

    function system(os) {
        page.removeClass('windows unix').addClass(os);
        page.find('[data-os]').each(function() {
            var on = $(this).data('os') === os;
            $(this).toggleClass('btn-primary', on).toggleClass('btn-default', !on)
                   .attr('aria-pressed', on);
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
    // The hidden blocks moved the page: go back to the guide asked
    if (location.hash) {
        var asked = document.getElementById(location.hash.slice(1));
        if (asked) { asked.scrollIntoView(); }
    }
});
