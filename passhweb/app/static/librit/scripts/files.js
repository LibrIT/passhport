// Names of files come from the server: always put as text, never as HTML
$(document).ready(function () {
    var page = $('main'), socket = null, folder = null, last = null
    var sort = 'name', down = false, hidden = true
    // Upload: folders to create and files to send, one after the other
    var queue = [], current = null, request = null, answer = null, failed = []
    var count = 0, done = 0, total = 0, sent = 0, reading = 0, batch = 0, SMALL = 1000000

    function send(message) {
        if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(message))
    }

    function inside(name, where) { return (where || folder).replace(/\/$/, '') + '/' + name }
    function icon(name) { return $('<i>').addClass((/^(file|hdd)/.test(name) ? 'far' : 'fa') + ' fa-' + name) }

    // buttons: {text: function}. The question about a copy has its own box: a
    // message must not replace it
    function tell(text, buttons, place) {
        var box = $(place || '#message').empty().append($('<span>').text(text))
        $.each(buttons || {'OK': function () {}}, function (label, action) {
            box.append($('<button type="button" class="pill">').text(label).click(function () { box.prop('hidden', true); action() }))
        })
        box.prop('hidden', false)
    }

    function size(n) {
        var units = ['B', 'KB', 'MB', 'GB', 'TB'], i = 0
        while (n >= 1000 && i < 4) { n = n / 1000; i++ }
        return (i && n < 10 ? n.toFixed(1) : Math.round(n)) + ' ' + units[i]
    }

    function plural(n, word) { return n + ' ' + word + (n > 1 ? 's' : '') }

    function open(path) {
        $('#message').prop('hidden', true)
        send({do: 'list', path: path})
    }

    // The list ------------------------------------------------------------

    var LOOKS = [[/\.(png|jpe?g|gif|svg|webp|bmp|ico|tiff?)$/i, 'file-image image'],
                 [/\.pdf$/i, 'file-pdf pdf'],
                 [/\.(zip|tar|gz|tgz|bz2|xz|zst|7z|rar|deb|rpm|jar)$/i, 'file-archive pack'],
                 [/\.(sh|py|js|html?|css|php|c|h|go|rs|java|pl|rb|sql|json|xml|ya?ml)$/i, 'file-code code'],
                 [/\.(mp4|mkv|avi|mov|webm)$/i, 'file-video'], [/\.(mp3|ogg|wav|flac)$/i, 'file-audio'],
                 [/\.(docx?|odt)$/i, 'file-word'], [/\.(xlsx?|ods|csv)$/i, 'file-excel image'],
                 [/\.(txt|log|md|conf|cfg|ini)$/i, 'file-alt']]

    function look(file) {
        if (file.kind !== 'file') return file.kind === 'folder' ? 'folder' : 'cog'
        for (var i = 0; i < LOOKS.length; i++) if (LOOKS[i][0].test(file.name)) return LOOKS[i][1]
        return 'file'
    }

    function compare(a, b) {
        if ((a.kind === 'folder') !== (b.kind === 'folder')) return a.kind === 'folder' ? -1 : 1
        var names = a.name.localeCompare(b.name, undefined, {numeric: true}), way = down ? -1 : 1
        return sort === 'name' ? names * way : ((a[sort] || 0) - (b[sort] || 0)) * way || names
    }

    function show(message) {
        last = message
        folder = message.path
        var bar = $('#path').empty().append($('<button type="button" title="/">').append(icon('hdd')).click(function () { open('/') })), path = ''
        $.each(folder.split('/').filter(Boolean), function (i, name) {
            var here = path += '/' + name
            bar.append(icon('angle-right'), $('<button type="button">').text(name).click(function () { open(here) }))
        })
        var dots = message.files.filter(function (f) { return f.name[0] === '.' }).length
        var files = message.files.filter(function (f) { return hidden || f.name[0] !== '.' }).sort(compare)
        $('th button').each(function () {
            $(this).find('i').remove()
            if ($(this).data('sort') === sort) $(this).append(icon(down ? 'caret-down' : 'caret-up'))
        })
        var rows = $('#files').empty()
        $.each(files, function (i, file) {
            var path = inside(file.name), row = $('<tr>'), name = $(file.kind === 'other' ? '<span class="name">' : '<button type="button" class="name">')
            name.append(icon(look(file)), $('<span>').text(file.name)).attr('title', file.name)
            function get() {
                if (file.kind === 'folder') {
                    reading++
                    tell('Reading the folder ' + file.name + '...', {})
                }
                send({do: file.kind === 'folder' ? 'archive' : 'get', path: path})
                return false
            }
            if (file.kind === 'folder') row.addClass('folder').data('path', path).click(function () { open(path) })
            else if (file.kind === 'file') name.click(get)
            rows.append(row.append($('<td>').append(name),
                $('<td class="size">').text(file.size === null ? '' : size(file.size)),
                $('<td class="date">').text(file.date ? new Date(file.date * 1000).toLocaleString([], {dateStyle: 'medium', timeStyle: 'short'}) : ''),
                $('<td class="act">').append(file.kind === 'other' ? '' : $('<button type="button" class="get">').append(icon('download')).click(get)
                    .attr({title: file.kind === 'folder' ? 'Download this folder (zip)' : 'Download', 'aria-label': 'Download ' + file.name}))))
        })
        $('#list').prop('hidden', !files.length)
        $('#empty').prop('hidden', !!files.length)
        var folders = files.filter(function (f) { return f.kind === 'folder' }).length
        var note = $('#note').text(message.more ? 'Only the first ' + message.files.length + ' are shown.' :
            [folders && plural(folders, 'folder'), files.length > folders && plural(files.length - folders, 'file') +
            ' (' + size(files.reduce(function (n, f) { return n + (f.size || 0) }, 0)) + ')'].filter(Boolean).join(', '))
        if (dots) note.append(files.length ? ' - ' : '', $('<button type="button">').text((hidden ? 'Hide ' : 'Show ') + plural(dots, 'hidden file'))
            .click(function () { hidden = !hidden; show(last) }))
        $('.send').prop('disabled', false)
    }

    // Upload --------------------------------------------------------------

    function add(item) {
        queue.push(item)
        count++
        if (item.file) total += item.file.size
    }

    function progress(loaded) {
        $('#sending').prop('hidden', !current)
        if (!current) return
        $('#doing').text((count > 1 ? (done + 1) + ' of ' + count + ': ' : '') + current.path.split('/').pop()).attr('title', current.path)
        // Many small files also take time
        $('#progress').attr('max', total + count * SMALL).val(sent + loaded + done * SMALL)
    }

    function next() {
        if (current) return
        if (!queue.length) {
            if (failed.length) tell(failed.slice(0, 5).join('\n') + (failed.length > 5 ? '\n... and ' + (failed.length - 5) + ' more.' : ''))
            if (count && folder) send({do: 'list', path: folder})
            count = done = total = sent = 0
            answer = null
            failed = []
            return progress(0)
        }
        current = queue.shift()
        progress(0)
        if (current.file) put(answer === 'replace')
        else send({do: 'folder', path: current.path})
    }

    function put(overwrite) { send({do: 'put', path: current.path, size: current.file.size, overwrite: overwrite}) }

    function over(problem) {
        if (problem) {
            failed.push(current.path + ': ' + problem)
            // Without its folder, nothing in it can be sent
            var start = current.path + '/'
            if (!current.file) queue = queue.filter(function (item) {
                if (item.path.indexOf(start)) return true
                count--
                if (item.file) total -= item.file.size
            })
        }
        done++
        if (current.file) sent += current.file.size
        current = request = null
        $('#question').prop('hidden', true)
        next()
    }

    function upload(address) {
        request = new XMLHttpRequest()
        request.open('PUT', address)
        request.upload.onprogress = function (event) { progress(event.loaded) }
        request.onload = function () { over(this.status === 200 ? null : this.responseText.slice(0, 300)) }
        request.onerror = function () { over('not sent, the connection was cut or the file can\'t be read.') }
        request.send(current.file)
    }

    function exists() {
        if (answer) return answer === 'replace' ? put(true) : over()
        var choices = {'Replace': function () { put(true) }, 'Keep it': function () { over() }}
        if (queue.some(function (item) { return item.file })) {
            choices['Replace all'] = function () { answer = 'replace'; put(true) }
            choices['Keep all'] = function () { answer = 'keep'; over() }
        }
        tell(current.path + ' already exists on the server.', choices, '#question')
    }

    function stop() {
        batch++
        queue = []
        var started = !!request
        if (request) { request.onload = request.onerror = null; request.abort() }
        if (current) over(started ? 'cancelled, this file is not complete on the server.' : null)
    }

    // Folder of the user, with everything in it, added to items. where: folder
    // of the server
    function walk(entry, where, items) {
        return new Promise(function (resolve) {
            var path = inside(entry.name, where)
            function wrong() { items.push({path: path, wrong: true}); resolve() }
            if (entry.isFile) return entry.file(function (file) { items.push({file: file, path: path}); resolve() }, wrong)
            items.push({path: path})
            var reader = entry.createReader()
            // Given by parts, until an empty one
            function more() {
                reader.readEntries(function (entries) {
                    if (!entries.length) return resolve()
                    entries.reduce(function (before, e) { return before.then(function () { return walk(e, path, items) }) }, Promise.resolve()).then(more)
                }, wrong)
            }
            more()
        })
    }

    function dropped(event, where) {
        // Read now: the browser empties the list after the event
        var entries = $.map($.makeArray(event.dataTransfer.items || []), function (item) {
            return item.kind === 'file' && item.webkitGetAsEntry ? item.webkitGetAsEntry() : null
        })
        if (!entries.length) return chosen(event.dataTransfer.files, where)
        var items = [], mine = batch
        entries.reduce(function (before, e) { return before.then(function () { return walk(e, where, items) }) }, Promise.resolve()).then(function () {
            if (mine !== batch) return // cancelled or disconnected since
            $.each(items, function (i, item) {
                if (item.wrong) failed.push(item.path + ': can\'t be read on this computer.')
                else add(item)
            })
            next()
        })
    }

    // Files of the two buttons: with their folders for the second one
    function chosen(files, where) {
        var known = {}
        $.each(files, function (i, file) {
            var names = (file.webkitRelativePath || file.name).split('/'), path = where
            $.each(names.slice(0, -1), function (i, name) {
                path = inside(name, path)
                if (!known[path]) add({path: path})
                known[path] = true
            })
            add({file: file, path: inside(names[names.length - 1], path)})
        })
        next()
    }

    // Connection ----------------------------------------------------------

    function received(message) {
        var mine = current && message.path === current.path
        if ((message.get || message.archive) && reading) {
            reading--
            $('#message').prop('hidden', true)
        }
        if (message.files) show(message)
        else if (message.get) $('<a download>').attr('href', message.get)[0].click()
        else if (message.put) { if (mine && !request) upload(message.put) }
        else if (message.made) { if (current && !current.file && message.made === current.path) over() }
        else if (message.exists) { if (current && message.exists === current.path) exists() }
        else if (message.error) {
            // Refused before the upload: it is not for a download
            if (mine) over(message.error)
            else {
                reading = 0
                tell(message.error)
            }
        }
    }

    function ended(text) {
        if (request) text += ' ' + current.path + ' is not complete on the server.'
        if (request) { request.onload = request.onerror = null; request.abort() }
        socket = request = current = folder = last = answer = null
        queue = []
        failed = []
        count = done = total = sent = reading = 0
        batch++
        $('#question, #sending, #list, #empty').prop('hidden', true)
        $('#files, #path, #note').empty()
        $('.send').prop('disabled', true)
        tell(text, {'Reconnect': connect})
    }

    // The ticket is asked at the last moment: it works once, for a few seconds
    function connect() {
        $('#path').text('Connecting...')
        $.post({url: '/ajax/webfiles/' + encodeURIComponent(page.data('target')),
                headers: {'X-CSRFToken': $('meta[name=csrf-token]').attr('content')}})
        .done(function (ticket) {
            var reason = null
            socket = new WebSocket(location.origin.replace(/^http/, 'ws') + '/webssh/files/' + ticket)
            socket.onmessage = function (event) {
                var message = JSON.parse(event.data)
                if (message.error && !folder) reason = message.error
                else received(message)
            }
            socket.onclose = function (event) { ended(event.code === 4429 ? 'Too many pages are open, close some of them.' : reason || (folder ? 'Connection closed.' : 'The files service doesn\'t answer.')) }
        })
        .fail(function (request) {
            // Second factor too old, or session of passhweb closed: this page asks for it
            if (request.status === 401) window.location.reload()
            else ended(request.status === 403 ? 'You can\'t access the files of this server.' : 'PaSSHport doesn\'t answer.')
        })
    }

    $('#send').click(function () { $('#chosen').click() })
    $('#sendfolder').click(function () { $('#chosenfolder').click() })
    $('#chosen, #chosenfolder').change(function () { if (folder) chosen(this.files, folder); this.value = '' })
    $('#cancel').click(stop)
    $('th button').click(function () {
        var by = $(this).data('sort')
        // The biggest and the newest first
        down = by === sort ? !down : by !== 'name'
        sort = by
        if (last) show(last)
    })

    // A file dropped on a folder of the list goes in it
    function under(event) { return $(event.target).closest('tr.folder') }
    function light(event) {
        var row = event ? under(event) : $()
        $('tr.over').not(row).removeClass('over')
        row.addClass('over')
        $('body').toggleClass('over', !!event)
        $('#drop').prop('hidden', !event)
        if (event) $('#where').text('Send to ' + (row.data('path') || folder))
    }
    $(document).on('dragover', function (event) {
        event.preventDefault()
        var types = event.originalEvent.dataTransfer.types
        if (folder && $.inArray('Files', types) >= 0) light(event)
        else event.originalEvent.dataTransfer.dropEffect = 'none'
    }).on('dragleave', function (event) { if (!event.originalEvent.relatedTarget) light() })
    .on('drop', function (event) {
        event.preventDefault()
        var where = under(event).data('path') || folder
        light()
        if (folder) dropped(event.originalEvent, where)
    })
    window.addEventListener('beforeunload', function (event) { if (current) event.preventDefault() })
    connect()
})
