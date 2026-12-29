$(document).ready(function () {
    var box = $('#terminal')
    var socket = null
    var term = new Terminal({cursorBlink: true, scrollback: 5000, fontSize: 15, theme: {background: '#121314'},
                             fontFamily: 'Consolas, Menlo, "DejaVu Sans Mono", monospace'})
    var fit = new FitAddon.FitAddon()
    term.loadAddon(fit)
    term.open(box[0])

    function send(message) {
        if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(message))
    }

    function resize() {
        fit.fit()
        send(['set_size', term.rows, term.cols, box.height(), box.width()])
    }

    function ended(text) {
        socket = null
        $('#ended span').text(text)
        $('#ended').show()
    }

    // Ctrl-C copies when some text is selected, else it interrupts. Ctrl-V
    // pastes. With Shift too, as in the other terminals
    term.attachCustomKeyEventHandler(function (event) {
        if (event.type !== 'keydown' || !event.ctrlKey || event.altKey) return true
        var key = event.key.toLowerCase()
        if (key === 'c' && term.hasSelection()) {
            document.execCommand('copy')
            term.clearSelection()
            event.preventDefault()
            return false
        }
        if (key === 'c' && event.shiftKey) event.preventDefault()
        return !(key === 'v' || key === 'c' && event.shiftKey)
    })

    // The ticket is asked at the last moment: it works once, for a few seconds
    function connect() {
        $('#ended').hide()
        term.reset()
        $.post({url: '/ajax/webssh/' + encodeURIComponent(box.data('target')),
                headers: {'X-CSRFToken': $('meta[name=csrf-token]').attr('content')}})
        .done(function (ticket) {
            socket = new WebSocket(location.origin.replace(/^http/, 'ws') + '/webssh/' + ticket)
            var opened = false
            socket.onmessage = function (event) {
                var message = JSON.parse(event.data)
                if (message[0] === 'setup') { opened = true; resize(); term.focus() }
                if (message[0] === 'stdout') term.write(message[1])
            }
            socket.onclose = function (event) {
                ended(event.code === 4429 ? 'Too many terminals are open, close some of them.' : opened ? 'Session closed.' : 'The terminal service doesn\'t answer.')
            }
        })
        .fail(function (request) {
            // Second factor too old, or session of passhweb closed: this page asks for it
            if (request.status === 401) window.location.reload()
            else ended(request.status === 403 ? 'You can\'t access this server.' : 'PaSSHport doesn\'t answer.')
        })
    }

    term.onData(function (data) { send(['stdin', data]) })
    window.addEventListener('resize', resize)
    // Ctrl-W closes the tab: ask first
    window.addEventListener('beforeunload', function (event) { if (socket) event.preventDefault() })
    $('#ended button').click(connect)
    connect()
})
