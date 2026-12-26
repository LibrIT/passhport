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

    // The ticket is asked at the last moment: it works once, for a few seconds
    function connect() {
        $('#ended').hide()
        term.reset()
        $.post({url: '/ajax/webssh/' + encodeURIComponent(box.data('target')),
                headers: {'X-CSRFToken': $('meta[name=csrf-token]').attr('content')}})
        .done(function (ticket) {
            var opened = new WebSocket(location.origin.replace(/^http/, 'ws') + '/webssh/' + ticket)
            socket = opened
            opened.onmessage = function (event) {
                var message = JSON.parse(event.data)
                if (message[0] === 'setup') { resize(); term.focus() }
                if (message[0] === 'stdout') term.write(message[1])
            }
            opened.onclose = function () { ended('Session closed.') }
        })
        .fail(function (request) { ended(request.responseText.slice(0, 200) || 'passhweb doesn\'t answer.') })
    }

    term.onData(function (data) { send(['stdin', data]) })
    window.addEventListener('resize', resize)
    // Ctrl-W closes the tab: ask first
    window.addEventListener('beforeunload', function (event) { if (socket) event.preventDefault() })
    $('#ended button').click(connect)
    connect()
})
