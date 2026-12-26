// Names of files come from the server: always put as text, never as HTML
$(document).ready(function () {
    var page = $('main'), socket = null, folder = null
    var queue = [], current = null, request = null

    function send(message) {
        if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(message))
    }

    function inside(name) { return folder.replace(/\/$/, '') + '/' + name }

    // buttons: {text: function}. The question about a copy has its own box: a
    // message must not replace it
    function tell(text, buttons, place) {
        var box = $(place || '#message').empty().append($('<span>').text(text))
        $.each(buttons || {'OK': function () {}}, function (label, action) {
            box.append($('<button type="button">').text(label).click(function () { box.hide(); action() }))
        })
        box.show()
    }

    function size(n) {
        var units = ['B', 'KB', 'MB', 'GB', 'TB'], i = 0
        while (n >= 1000 && i < 4) { n = n / 1000; i++ }
        return (i && n < 10 ? n.toFixed(1) : Math.round(n)) + ' ' + units[i]
    }

    function link(text, action) { return $('<button type="button" class="link">').text(text).click(action) }

    function open(path) {
        return function () {
            $('#message').hide()
            send({do: 'list', path: path})
        }
    }

    function show(message) {
        folder = message.path
        var bar = $('#path').empty().append(link('/', open('/'))), path = ''
        $.each(folder.split('/').filter(Boolean), function (i, name) {
            path += '/' + name
            bar.append(i ? '/' : '', link(name, open(path)))
        })
        var rows = $('#files').empty()
        $.each(message.files, function (i, file) {
            var path = inside(file.name), icon = {folder: 'folder', file: 'file-o'}[file.kind] || 'cog'
            var name = $('<td>').append($('<i class="fa">').addClass('fa-' + icon))
            if (file.kind === 'folder') name.append(link(file.name, open(path)))
            else if (file.kind === 'file') name.append(link(file.name, function () { send({do: 'get', path: path}) }).attr('title', 'Download'))
            else name.append($('<span>').text(file.name))
            rows.append($('<tr>').append(name,
                $('<td class="num">').text(file.size === null ? '' : size(file.size)),
                $('<td class="num">').text(file.date ? new Date(file.date * 1000).toLocaleString([], {dateStyle: 'short', timeStyle: 'short'}) : '')))
        })
        $('#note').text(message.more ? 'Only the first ' + message.files.length + ' are shown.' : message.files.length ? '' : 'Empty folder.')
        $('#send').prop('disabled', false)
    }

    // One file after the other
    function add(files) {
        if (!folder || !socket) return
        $.each(files, function (i, file) {
            var line = $('<div>').text(file.name).append($('<progress value="0">').attr('max', file.size || 1)).appendTo('#sending')
            queue.push({file: file, path: inside(file.name), line: line})
        })
        next()
    }

    function next() {
        if (current || !queue.length) return
        current = queue.shift()
        send({do: 'put', path: current.path, size: current.file.size})
    }

    function over(refresh) {
        if (current) current.line.remove()
        current = request = null
        $('#question').hide()
        if (refresh && folder) send({do: 'list', path: folder})
        next()
    }

    function upload(address) {
        var copy = current
        request = new XMLHttpRequest()
        request.open('PUT', address)
        request.upload.onprogress = function (event) { copy.line.find('progress').val(event.loaded) }
        request.onload = function () {
            if (this.status !== 200) tell(copy.file.name + ': ' + this.responseText.slice(0, 300))
            over(true)
        }
        // A folder dropped on the page arrives here too
        request.onerror = function () { tell(copy.file.name + ': not sent (a folder can\'t be sent).'); over(true) }
        request.send(copy.file)
    }

    function received(message) {
        if (message.files) show(message)
        else if (message.get) $('<a download>').attr('href', message.get)[0].click()
        else if (message.put) { if (current && !request && message.path === current.path) upload(message.put) }
        else if (message.exists) tell(message.exists + ' already exists.', {
            'Replace': function () { send({do: 'put', path: current.path, size: current.file.size, overwrite: true}) },
            'Keep it': function () { over(false) }}, '#question')
        else if (message.error) {
            tell(message.error)
            // Refused before the upload: it is not for a download
            if (current && message.path === current.path) over(false)
        }
    }

    function ended(text) {
        if (request) { request.onload = request.onerror = null; request.abort() }
        socket = request = null
        folder = current = null
        $('#question').hide()
        queue = []
        $('#sending, #files, #path, #note').empty()
        $('#send').prop('disabled', true)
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
            socket.onclose = function () { ended(reason || (folder ? 'Connection closed.' : 'The files service doesn\'t answer.')) }
        })
        .fail(function (request) {
            // Second factor too old, or session of passhweb closed: this page asks for it
            if (request.status === 401) window.location.reload()
            else ended(request.status === 403 ? 'You can\'t access the files of this server.' : 'passhweb doesn\'t answer.')
        })
    }

    $('#send').click(function () { $('#chosen').click() })
    $('#chosen').change(function () { add(this.files); this.value = '' })
    $(document).on('dragover', function (event) { event.preventDefault(); page.addClass('over') })
        .on('dragleave drop', function () { page.removeClass('over') })
        .on('drop', function (event) { event.preventDefault(); add(event.originalEvent.dataTransfer.files) })
    window.addEventListener('beforeunload', function (event) { if (current) event.preventDefault() })
    connect()
})
