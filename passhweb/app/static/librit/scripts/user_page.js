// Page of a user: tabs, changes to save, choices of a new user
$(document).ready(function () {
    var form = $('#userform'), tabs = $('.person .tabs a')

    // Tabs: "#keys" is the panel "tab-keys", "#sshkeys" is inside it
    function open(hash) {
        var name = /^#[\w-]+$/.test(hash) ? hash.slice(1) : 'overview'
        var panel = $('#tab-' + name).add($('#' + name).closest('.panel')).first()
        if (!panel.length) panel = $('.person .panel').first()
        tabs.each(function () {
            var on = $(this).attr('aria-controls') === panel.attr('id')
            $(this).attr({'aria-selected': on, tabindex: on ? 0 : -1})
        })
        $('.person .panel').each(function () { this.hidden = this !== panel[0] })
        // The same tab once it is saved
        form.attr('action', location.pathname + panel.attr('id').replace('tab-', '#'))
    }
    if (tabs.length) {
        tabs.click(function (event) {
            event.preventDefault()
            history.replaceState(null, '', $(this).attr('href'))
            open($(this).attr('href'))
        }).keydown(function (event) {
            var step = {ArrowRight: 1, ArrowLeft: -1}[event.key]
            if (step) tabs.eq((tabs.index(this) + step + tabs.length) % tabs.length).focus().click()
        })
        $(window).on('hashchange', function () { open(location.hash) })
        open(location.hash)
        // A wrong field is shown, even in another tab
        form[0].addEventListener('invalid', function (event) { open('#' + event.target.id) }, true)
    }
    // Enter in "Add a key" adds the key
    $('#newsshkeycomment').keydown(function (event) {
        if (event.key === 'Enter') { event.preventDefault(); $('#sshkeyadd').click() }
    })

    // Changes to save
    var bar = $('#savebar'), saved = form.serialize(), leaving = false
    function changed() { return bar.length && form.serialize() !== saved }
    function show() { bar.prop('hidden', !changed()) }
    form.on('input change hours', show).on('reset', function () {
        setTimeout(function () { $('#login_hours').trigger('undo'); show() })
    }).on('submit', function () { leaving = true })
    window.addEventListener('beforeunload', function (event) { if (!leaving && changed()) event.preventDefault() })
    show()

    // End of the account
    $('#endpresets').prop('hidden', false).on('click', 'button', function () {
        var days = $(this).data('days'), end = new Date()
        end.setDate(end.getDate() + Number(days))
        function two(n) { return ('0' + n).slice(-2) }
        $('#ends').val(days === '' ? '' : end.getFullYear() + '-' + two(end.getMonth() + 1) + '-' + two(end.getDate()) + 'T18:00').trigger('change')
    })

    // Every group which gives an access
    $('#usertargets').on('click', '.more', function () {
        $(this).attr('aria-expanded', 'true').prop('hidden', true).next().prop('hidden', false)
    })

    // Targets: there can be hundreds of them
    if ($('#usertargets').length) {
        var list = $('#usertargets').DataTable({pageLength: 20, lengthChange: false, autoWidth: false, dom: 'tip',
                                                language: {info: '_START_ to _END_ of _TOTAL_', infoEmpty: '', infoFiltered: '(_MAX_ in all)',
                                                           zeroRecords: 'No target found'}})
        $.fn.dataTable.ext.search.push(function (settings, data, index) {
            var group = $('#groupfilter').val()
            return !group || $(list.row(index).node()).attr('data-through').includes('|' + group + '|')
        })
        $('#targetfilter').on('input', function () { list.search(this.value).draw() })
            .keydown(function (event) { if (event.key === 'Enter') event.preventDefault() })
        $('#groupfilter').change(function () { list.draw() })
        $('.showgroup').click(function () {
            $('#targetfilter').val('')
            list.search('')
            $('#groupfilter').val($(this).attr('data-group')).change()
            tabs.filter('[href="#targets"]').click()
        })
    }

    // Code of a new user
    $('#copycode').click(function () {
        var range = document.createRange(), button = $(this)
        range.selectNodeContents($('#newcode code')[0])
        getSelection().removeAllRanges()
        getSelection().addRange(range)
        button.text(document.execCommand('copy') ? 'Copied' : 'Press Ctrl-C')
    })
    $('#closecode').click(function () { $('#newcode').remove() })

    // New user: with a key, or only the browser
    var method = $('#mfa_method')
    $('#connectswith').prop('hidden', false).change(function () {
        var key = $(this).find(':checked').val() === 'key'
        $('#withkey').prop('hidden', !key)
        $('#withbrowser').prop('hidden', key)
        $('#sshkey').prop('required', key)
        if (!key) $('#sshkey').val('')
        method.find('option[value=""], option[value="none"]').prop({hidden: !key, disabled: !key})
        if (!key && !method.find(':checked').is(':enabled')) method.val('choice')
        if (key && method.val() === 'choice') method.val('')
    }).change()
})
