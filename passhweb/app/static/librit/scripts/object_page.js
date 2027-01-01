// Pages of a user, a target...: tabs, changes to save, lists, choices of a
// new user
$(document).ready(function () {
    var form = $('#objectform'), tabs = $('.object .tabs a')

    // Tabs: "#keys" is the panel "tab-keys", "#sshkeys" is inside it
    function open(hash) {
        var name = /^#[\w-]+$/.test(hash) ? hash.slice(1) : 'overview'
        var panel = $('#tab-' + name).add($('#' + name).closest('.panel')).first()
        if (!panel.length) panel = $('.object .panel').first()
        tabs.each(function () {
            var on = $(this).attr('aria-controls') === panel.attr('id')
            $(this).attr({'aria-selected': on, tabindex: on ? 0 : -1})
        })
        $('.object .panel').each(function () { this.hidden = this !== panel[0] })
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
        $('#ends').val(days === '' ? '' : end.getFullYear() + '-' + two(end.getMonth() + 1) + '-' + two(end.getDate()) + 'T18:00').trigger('change')
    })

    // Lists: there can be hundreds of lines. Above: a search and a filter
    $('.object').on('click', '.more:not(.showgroup)', function () {
        $(this).attr('aria-expanded', 'true').prop('hidden', true).next().prop('hidden', false)
    })
    if ($('.paged').length) $.fn.dataTable.ext.search.push(function (settings, data, index) {
        var group = $(settings.nTable).closest('.panel').find('[data-group]').first().val()
        return !group || ($(settings.aoData[index].nTr).attr('data-through') || '').includes('|' + group + '|')
    })
    $('.paged').each(function () {
        var panel = $(this).closest('.panel')
        var list = $(this).DataTable({pageLength: 20, lengthChange: false, autoWidth: false, dom: 'tip',
                                      columnDefs: [{targets: 'nosort', orderable: false}],
                                      language: {info: '_START_ to _END_ of _TOTAL_', infoEmpty: '', infoFiltered: '(_MAX_ in all)',
                                                 zeroRecords: 'Nothing found'},
                                      drawCallback: function () {
                                          var api = this.api()
                                          $(api.table().container()).find('.dataTables_paginate').toggle(api.page.info().pages > 1)
                                      }})
        panel.find('[data-search]').on('input', function () { list.search(this.value).draw() })
            .keydown(function (event) { if (event.key === 'Enter') event.preventDefault() })
        panel.find('select[data-group]').change(function () { list.draw() })
    })
    // Number of a group: its lines in the list
    $('.showgroup').click(function () {
        var name = $(this).attr('data-tab')
        var panel = name ? $('#tab-' + name) : $('.paged').first().closest('.panel')
        panel.find('[data-search]').val('').trigger('input')
        panel.find('select[data-group]').val($(this).attr('data-group')).change()
        tabs.filter('[aria-controls="' + panel.attr('id') + '"]').click()
    })

    // Accesses: add, change the end, remove. The page is loaded again
    var path = location.pathname.split('/')
    var here = decodeURIComponent(path[path.length - 1])
    // to: name of a line, in a list. The smallest is added to the other one:
    // a user to a target, even from the page of the user
    function access(act, kind, member, end, to) {
        var data = {}, element = to ? here : path[path.length - 2], name = to || here
        var size = {user: 0, manager: 0, usergroup: 1, target: 2, targetgroup: 3}
        if (size[kind] > size[element]) { // a usergroup is added to a target
            [element, kind, name, member] = [kind, element, member, name]
        }
        data[kind === 'manager' ? 'username' : (kind === element ? 'sub' : '') + kind + 'name'] = member
        data[element + 'name'] = name
        if (end !== undefined) data.expires_at = end || 'unlimited'
        return $.post('/ajax/addrm/' + act + '/' + element + '/' + kind, data)
    }
    function failed(request) {
        bootbox.alert({message: $('<div>').text(request.responseText || 'PaSSHport doesn\'t answer').html(),
                       callback: function () { location.reload() }})
    }
    // Choice of an end. Hours are counted by the clock of the server
    var ahead = new Date($('.object').attr('data-now')) - new Date()
    function two(n) { return ('0' + n).slice(-2) }
    function endof(box) {
        var choice = box.find('.end').val()
        if (choice === 'date') return box.find('.enddate').val()
        if (!choice) return ''
        var d = new Date(Date.now() + ahead + choice * 3600000)
        return d.getFullYear() + '-' + two(d.getMonth() + 1) + '-' + two(d.getDate()) + 'T' + two(d.getHours()) + ':' + two(d.getMinutes())
    }
    $(document).on('change', '.end', function () {
        $(this).siblings('.enddate').prop('hidden', this.value !== 'date').filter(':visible').focus()
    })
    $('.showadd').click(function () {
        var boxes = $(this).closest('.panel').find('.add'), kind = $(this).attr('data-show')
        var box = kind ? boxes.filter('[data-kind="' + kind + '"]') : boxes
        boxes.not(box).prop('hidden', true)
        box.prop('hidden', !box.prop('hidden')).find('input').first().focus()
    })
    $('.object .add').on('click', '.addaccess', function () {
        var box = $(this).closest('.add'), input = box.find('input[type="text"]')
        var members = typedNames(input.attr('id')), end = box.find('.end').length ? endof(box) : undefined
        if (!members.length) return input.focus()
        if (end === '' && box.find('.end').val() === 'date') return box.find('.enddate').focus()
        var button = $(this).prop('disabled', true), to = box.attr('data-to')
        // One after the other: the errors of all of them
        var errors = [], added = []
        members.reduce(function (before, member) {
            return before.then(function () {
                return access('add', box.attr('data-kind'), member, end, to).then(function () { added.push(member) }, function (request) {
                    errors.push(member + ': ' + (request.responseText || 'PaSSHport doesn\'t answer').replace('ERROR: ', ''))
                })
            })
        }, Promise.resolve()).then(function () {
            button.prop('disabled', false)
            if (to) return box.trigger('added', [added, errors])
            leaving = !changed()
            errors.length ? failed({responseText: errors.join('\n')}) : location.reload()
        })
    }).on('keydown', 'input', function (event) {
        // names.js takes the first Enter to choose a name
        if (event.key === 'Enter') {
            if (!event.isDefaultPrevented()) $(this).closest('.add').find('.addaccess').click()
            event.preventDefault()
        }
    })
    $('.object').on('click', '.removeaccess', function () {
        var button = $(this), name = button.attr('data-name')
        bootbox.confirm({message: $('<div>').text('Remove ' + name + ' from ' + here + '?').html(), callback: function (yes) {
            if (yes) access('rm', button.attr('data-kind'), name).done(function () { location.reload() }).fail(failed)
        }})
    }).on('click', '.changeend', function () {
        var button = $(this), name = button.attr('data-name'), end = button.attr('data-end')
        var box = $('<div class="object endbox">').append($('.object .add .end').first().clone(), $('.object .add .enddate').first().clone())
        box.find('.end').val(end ? 'date' : '')
        box.find('.enddate').val(end).prop('hidden', !end)
        bootbox.confirm({title: $('<div>').text('End of the access of ' + name).html(), message: box, callback: function (yes) {
            // No date yet: it would be an access without end
            if (yes && !endof(box) && box.find('.end').val() === 'date') {
                box.find('.enddate').focus()
                return false
            }
            if (yes) access('add', button.attr('data-kind'), name, endof(box)).done(function () { location.reload() }).fail(failed)
        }})
    })

    // Root passwords: only when they are asked
    $('#showpasswords').click(function () {
        var button = $(this).prop('disabled', true)
        $.getJSON('/ajax/target/password/' + path[path.length - 1]).done(function (answer) {
            var list = $('<table class="list"><tbody></tbody></table>')
            answer.data.forEach(function (row) {
                // The cells are already escaped by the server
                list.find('tbody').append($('<tr>').append($('<td>').html(row[0]), $('<td>').append($('<code>').html(row[1]))))
            })
            button.replaceWith(answer.data.length ? list : $('<p class="soft">').text('None yet.'))
        }).fail(function (answer) {
            // Second factor, then back here
            if (answer.status === 401) window.location = '/login/again?next=' + encodeURIComponent(window.location.pathname + window.location.hash)
            else failed(answer)
        })
    })

    // Type of a target: SSH, remote desktop or database
    var PORTS = {ssh: 22, rdp: 3389, mysql: 3306, postgresql: 5432, oracle: 1521}, before
    $('#targettype').change(function () {
        var ssh = this.value === 'ssh', rdp = this.value === 'rdp'
        $('[data-ssh], [data-rdp]').each(function () {
            $(this).prop('hidden', !(ssh && this.hasAttribute('data-ssh') || rdp && this.hasAttribute('data-rdp')))
        })
        $('[data-db]').prop('hidden', ssh || rdp)
        $('label[for=login]').text(rdp ? 'Windows account' : 'Login')
        $('#login').attr('placeholder', rdp ? 'DOMAIN\\account' : 'root').prop('required', rdp)
        var port = $('#port').attr('placeholder', PORTS[this.value])
        if (before && port.val() === String(PORTS[before])) { port.val(PORTS[this.value]) }
        before = this.value
    }).change()

    $('#forgetcertificate').click(function () {
        var button = $(this).prop('disabled', true)
        $.post('/ajax/target/forgetcertificate/' + path[path.length - 1])
        .done(function () { button.text('The next connection remembers it') }).fail(failed)
    })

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
