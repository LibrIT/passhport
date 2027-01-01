// List of the targets, users, usergroups or targetgroups: figures which filter
// it, accesses given from a line
$(document).ready(function () {
    var table = $('#objects'), element = table.attr('data-element'), role = table.attr('data-role')
    if (!table.length) return // passhportd doesn't answer
    var people = role !== 'user', admin = role === 'admin', targets = element === 'target'
    var group = element === 'usergroup' || element === 'targetgroup'
    var now = $('.object').attr('data-now'), today = now.slice(0, 10).replace(/-/g, '')
    var soon = new Date(now + 'Z')
    soon.setUTCDate(soon.getUTCDate() + 15)
    soon = soon.toISOString().slice(0, 19)

    function esc(text) { return $('<div>').text(text).html().replace(/"/g, '&quot;').replace(/'/g, '&#39;') }
    function link(t, tab) { return esc('/edit/' + element + '/' + encodeURIComponent(t.name) + (tab ? '#' + tab : '')) }
    var filters = {
        all: function () { return true },
        down: function (t) { return t.down },
        nobody: function (t) { return !t.users },
        unused: function (t) { return !t.open && (t.unused || t.inactive) },
        blocked: function (t) { return t.state === 'no' },
        deactivated: function (t) { return t.deactivated },
        outside: function (t) { return t.in_directory === false },
        nomfa: function (t) { return t.mfa_method === 'none' },
        ending: function (t) { return t.ends && t.ends >= now && t.ends <= soon },
        live: function (t) { return t.open },
        nothing: function (t) { return !t.targets },
        nomanager: function (t) { return !t.managers.length }
    }

    // In a targetgroup. A usergroup is not wrong when a server is
    function broken(t) { return element === 'targetgroup' && t.down }

    // Cells: text to show, or value to sort and to search
    function name(t, type) {
        if (type === 'filter') return t.name + ' ' + t.comment + (t.superadmin ? ' superadmin' : '') + ' ' + (t.prints || []).join(' ')
        if (type !== 'display') return t.name.toLowerCase()
        var dot = '', title = '', text = t.comment
        if (people && group) {
            title = [t.users ? '' : 'No user', t.targets ? '' : 'No target',
                     broken(t) ? t.down + (t.down > 1 ? ' targets' : ' target') + ' unreachable' : ''].filter(Boolean).join(', ')
            dot = broken(t) && t.down === t.targets ? 'no' : title ? 'wait' : 'ok'
            title = title || 'Gives accesses'
            // The group itself never ends
            if (filters.ending(t)) text = 'An access ends on ' + t.ends.slice(0, 10) + (text ? ', ' + text : '')
        } else if (people && !targets) {
            dot = t.state
            title = t.why
        } else if (people && t.type === 'ssh') {
            dot = t.down ? 'no' : t.system ? 'ok' : 'none'
            title = {no: 'Unreachable since ' + t.down, ok: 'Reachable', none: t.reason || 'Not checked yet'}[dot]
        }
        // What is wrong is written, not only coloured
        if (dot === 'no' || dot === 'wait') text = title + (text ? ', ' + text : '')
        return (dot ? '<span class="dot ' + dot + '" role="img" title="' + esc(title) + '" aria-label="' + esc(title) + '"></span>' : '') +
               '<a href="' + link(t) + '">' + esc(t.name) + '</a>' + (t.superadmin ? ' <span class="role">superadmin</span>' : '') +
               (text ? '<span class="soft">' + esc(text) + '</span>' : '')
    }
    function hostname(t, type) {
        var port = {ssh: 22, mysql: 3306, postgresql: 5432, oracle: 1521}[t.type]
        var login = t.type === 'ssh' ? t.login + '@' : '', end = t.port === port ? '' : ':' + t.port
        if (type === 'sort') return t.hostname.toLowerCase()
        if (type !== 'display') return login + t.hostname + end
        return '<span class="soft">' + esc(login) + '</span>' + esc(t.hostname) + '<span class="soft">' + esc(end) + '</span>'
    }
    function system(t, type) {
        var text = t.type === 'ssh' ? t.system : t.type
        return type === 'display' ? esc(text).replace('GNU/Linux ', '') : text
    }
    function users(t, type) {
        if (type !== 'display') return t.users
        return '<a href="' + link(t, 'users') + '"' + (t.users ? '' : ' class="zero"') + '>' + t.users + '</a>'
    }
    function reached(t, type) {
        if (type !== 'display') return t.targets
        return '<a href="' + link(t, 'targets') + '"' + (t.targets ? '' : ' class="zero"') + '>' + t.targets + '</a>'
    }
    function mfa(t, type) { return type === 'display' ? esc(t.mfa_method) : t.mfa_method }
    function ends(t, type) {
        if (type === 'filter') return ''
        if (type !== 'display') return t.ends || '9999'
        return t.ends ? esc(t.ends.slice(0, 10)) : '<span class="soft">Never</span>'
    }
    function around(t, type) {
        if (type !== 'display') return t.groups
        return '<a href="' + link(t, 'groups') + '"' + (t.groups ? '' : ' class="zero"') + '>' + t.groups + '</a>'
    }
    function managers(t, type) {
        if (type !== 'display') return t.managers.join(' ')
        return t.managers.length ? '<a href="' + link(t, 'managers') + '">' + esc(t.managers[0]) + '</a>' +
            (t.managers.length > 1 ? ' <span class="soft">+ ' + (t.managers.length - 1) + '</span>' : '') : '<span class="soft">None</span>'
    }
    function groups(t, type) {
        var all = t.usergroups.concat(targets ? t.targetgroups : [])
        if (type === 'filter') return all.join(' ')
        // The targetgroups of a user: only their number
        var number = all.length + (targets ? 0 : t.targetgroups)
        if (type !== 'display') return number
        return '<a href="' + link(t, 'groups') + '" title="' + esc(all.join(', ')) + '"' + (number ? '' : ' class="zero"') + '>' + number + '</a>'
    }
    function last(t, type) {
        if (type === 'filter') return ''
        if (type !== 'display') return (t.open ? '1' : '0') + t.last
        if (t.open) return '<span class="dot ok"></span>Connected' + (t.open > 1 ? ' (' + t.open + ')' : '')
        if (!t.last) return '<span class="soft">Never</span>'
        var l = t.last
        return l.slice(0, 8) === today ? 'Today ' + l.slice(9, 11) + ':' + l.slice(11, 13)
                                       : l.slice(0, 4) + '-' + l.slice(4, 6) + '-' + l.slice(6, 8)
    }
    function actions(t, type) {
        if (type !== 'display') return ''
        var open = '', givable = admin ? {target: ['user', 'usergroup'], user: ['target', 'usergroup'], usergroup: ['user', 'target'],
                                         targetgroup: ['target', 'usergroup', 'user']}[element] : t.mine ? ['user'] : []
        if (t.connect) open = '<a class="act small" target="_blank" rel="noopener" href="' + esc((t.type === 'rdp' ? '/desktop/' : '/terminal/') + encodeURIComponent(t.name)) + '">Connect</a> '
        if (t.files) open += '<a class="act small" target="_blank" rel="noopener" href="' + esc('/files/' + encodeURIComponent(t.name)) + '">Files</a> '
        givable.forEach(function (kind) {
            open += '<button type="button" class="act small give" data-give="' + kind + '" aria-label="' + esc('Add a ' + kind + ' to ' + t.name) + '">+ ' + kind + '</button> '
        })
        return open
    }
    // DataTables reads the text to search as HTML when it has a "&"
    function column(title, render, more) {
        return $.extend({title: title, data: null, render: function (t, type) {
            var value = render(t, type)
            return type === 'filter' ? esc(String(value)) : value
        }}, more)
    }

    var rows = JSON.parse($('#rows').text()), filter = 'all'
    var wide = {className: 'wide line'}, number = {className: 'num'}, columns = [column(element[0].toUpperCase() + element.slice(1), name)]
    if (targets) columns.push(column('Hostname', hostname, {className: 'wide host'}))
    if (people && group) {
        columns.push(column('Users', users, number), column('Targets', reached, number))
        if (element === 'targetgroup') columns.push(columns.splice(1, 1)[0])
        columns.push(column('Groups', around, {className: 'num wide'}))
        if (element === 'usergroup') columns.push(column('Managers', managers, wide))
    } else if (people) columns.push(targets ? column('System', system, wide) : column('MFA', mfa, wide),
                             targets ? column('Users', users, number) : column('Targets', reached, number),
                             column('Groups', groups, {className: 'num wide'}), column('Last session', last, wide))
    if (people && !targets && !group) columns.push(column('Ends', ends, wide))
    if (admin || rows.some(function (t) { return t.connect || t.mine })) columns.push(column('', actions, {orderable: false, className: 'do'}))

    // Lists of choices above the table: what they look at in a line
    var choices = $('.choices'), values = targets ?
        [function (t) { return [t.type === 'ssh' ? t.system || 'Not known' : t.type === 'rdp' ? 'Remote desktop' : t.type] }, function (t) { return t.targetgroups }] :
        element === 'user' ? [function (t) { return [t.mfa_method] }, function (t) { return t.usergroups }] : []
    $.fn.dataTable.ext.search.push(function (settings, data, index, t) {
        if (settings.nTable !== table[0]) return true
        return filters[filter](t) && choices.get().every(function (select, i) {
            return !select.value || values[i](t).includes(select.value)
        })
    })
    var list = table.on('preDraw.dt', park).DataTable({
        data: rows, columns: columns, pageLength: 25, lengthChange: false, autoWidth: false, deferRender: true, dom: 'tip',
        language: {info: '_START_ to _END_ of _TOTAL_', infoEmpty: '', infoFiltered: '(_MAX_ in all)',
                   zeroRecords: 'Nothing found', emptyTable: 'Empty'},
        drawCallback: function () {
            var api = this.api()
            $(api.table().container()).find('.dataTables_paginate').toggle(api.page.info().pages > 1)
        }})

    // Figures and choices, from the same lines
    function options(select, names) {
        var count = {}, chosen = select.val()
        names.forEach(function (n) { if (n) count[n] = (count[n] || 0) + 1 })
        select.children().slice(1).remove()
        Object.keys(count).sort().forEach(function (n) { select.append($('<option>').val(n).text(n + ' (' + count[n] + ')')) })
        select.val(chosen in count ? chosen : '').prop('hidden', !Object.keys(count).length)
    }
    function figures() {
        $('[data-filter]').each(function () {
            var n = rows.filter(filters[$(this).attr('data-filter')]).length
            $(this).find('strong').text(n).attr('class', n ? $(this).attr('data-alert') || '' : '')
        })
        choices.each(function (i) { options($(this), [].concat.apply([], rows.map(values[i]))) })
    }
    function choose(name, keep) {
        filter = $('[data-filter="' + name + '"]').length ? name : 'all'
        $('[data-filter]').each(function () { $(this).attr('aria-pressed', $(this).attr('data-filter') === filter) })
        $('#downlink').prop('hidden', filter !== 'down' || !rows.some(filters.down))
        // Kept for the "Back" button of the browser
        if (!keep) history.replaceState(null, '', filter === 'all' ? location.pathname : '#' + filter)
        list.draw()
    }
    figures()
    choose(/^#\w+$/.test(location.hash) ? location.hash.slice(1) : 'all', true)
    $('[data-filter]').click(function () {
        var name = $(this).attr('data-filter')
        choose(name === filter ? 'all' : name)
    })
    choices.change(function () { list.draw() })
    $('#search').on('input', function () { list.search(this.value).draw() })
    if ($('#search').val()) $('#search').trigger('input')
    $('#showkeys').click(function () {
        var open = $(this).attr('aria-expanded') !== 'true'
        $(this).attr('aria-expanded', open)
        $('#targetkeys').prop('hidden', !open)
    })

    // Access given under the line
    function park() {
        $('#park').append($('#objects .add').prop('hidden', true))
        $('#objects .adding').remove()
        $('#objects .opened').removeClass('opened')
    }
    table.on('click', '.give', function () {
        var button = $(this), row = button.closest('tr'), box = $('.add[data-kind="' + button.attr('data-give') + '"]')
        var same = button.is('.opened')
        park()
        if (same) return
        button.add(row).addClass('opened')
        box.attr('data-to', list.row(row).data().name).prop('hidden', false).find('input').val('')
        box.find('.end').val('').change()
        row.after($('<tr class="adding">').append($('<td>').attr('colspan', columns.length).append(box)))
        box.find('input').first().focus()
    }).on('keydown', '.add', function (event) {
        if (event.key === 'Escape' && !event.isDefaultPrevented()) park()
    }).on('added', '.add', function (event, names, errors) {
        var to = $(this).attr('data-to'), what = names.join(', ')
        var into = targets || element === 'targetgroup' || $(this).attr('data-kind') === 'user'
        park()
        $('#done').text(what + (into ? ' added to ' + to : ' given to ' + to)).prop('hidden', !names.length)
        if (errors.length) bootbox.alert({message: $('<div>').text(errors.join('\n')).html()})
        $.getJSON('/ajax/list/' + element + 's').done(function (answer) {
            rows = answer.data
            list.clear().rows.add(rows).draw(false)
            figures()
        })
    })
})
