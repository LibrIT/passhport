// Remote desktop: pictures of rdp/browser.c, keys and mouse to it
$(function () {
    var canvas = $('#desktop')[0], paper = canvas.getContext('2d', {alpha: false})
    var socket = null, waiting = Promise.resolve(), clipboard = null, given = null
    var pressed = {}, started = false

    function send(text) {
        if (socket && socket.readyState === WebSocket.OPEN) socket.send(text)
    }

    /* Pictures */
    async function inflate(data) {
        var stream = new Blob([data]).stream().pipeThrough(new DecompressionStream('deflate'))
        return new Uint8ClampedArray(await new Response(stream).arrayBuffer())
    }

    async function show(buffer) {
        var view = new DataView(buffer), kind = String.fromCharCode(view.getUint8(0))
        var n = function (i) { return view.getUint16(1 + 2 * i, true) }
        if (kind === 'S') {
            canvas.width = n(0)
            canvas.height = n(1)
            place()
        } else if (kind === 'Z') {
            paper.putImageData(new ImageData(await inflate(buffer.slice(9)), n(2), n(3)), n(0), n(1))
        } else if (kind === 'J') {
            var picture = await createImageBitmap(new Blob([buffer.slice(9)], {type: 'image/jpeg'}))
            paper.drawImage(picture, n(0), n(1))
            picture.close()
        } else if (kind === 'F') {
            if (!started) {
                started = true
                $('#opening').hide()
                canvas.focus()
            }
            send('a')
        } else if (kind === 'P') {
            if (!n(2) || !n(3) || n(2) > 128 || n(3) > 128) return
            var small = document.createElement('canvas')
            small.width = n(2)
            small.height = n(3)
            small.getContext('2d').putImageData(new ImageData(new Uint8ClampedArray(buffer.slice(9)), n(2), n(3)), 0, 0)
            canvas.style.cursor = 'url(' + small.toDataURL() + ') ' + n(0) + ' ' + n(1) + ', default'
        } else if (kind === 'N') {
            canvas.style.cursor = 'none'
        } else if (kind === 'D') {
            canvas.style.cursor = 'default'
        } else if (kind === 'C') {
            clipboard = new TextDecoder().decode(new Uint8Array(buffer, 1)).replace(/\r\n/g, '\n')
            copied()
        }
    }

    /* Size: a pixel of the server is a pixel of the screen, unless it doesn't
       fit (server which doesn't change its size) */
    var ratio = 1
    function place() {
        var dpr = window.devicePixelRatio || 1
        ratio = Math.min(1 / dpr, innerWidth / canvas.width, innerHeight / canvas.height)
        canvas.style.width = canvas.width * ratio + 'px'
        canvas.style.height = canvas.height * ratio + 'px'
        canvas.style.left = Math.max(0, Math.floor((innerWidth - canvas.width * ratio) / 2)) + 'px'
        canvas.style.top = Math.max(0, Math.floor((innerHeight - canvas.height * ratio) / 2)) + 'px'
    }

    function size() {
        var dpr = window.devicePixelRatio || 1
        return [Math.min(8192, Math.max(200, Math.round(innerWidth * dpr))),
                Math.min(8192, Math.max(200, Math.round(innerHeight * dpr)))]
    }
    $(window).on('resize', function () {
        place()
        send('s ' + size().join(' '))
    })

    /* Mouse */
    var MOVE = 0x0800, DOWN = 0x8000, BUTTONS = [0x1000, 0x4000, 0x2000], next = null
    function mouse(flags, event) {
        var box = canvas.getBoundingClientRect()
        var x = Math.max(0, Math.min(canvas.width - 1, Math.round((event.clientX - box.left) / ratio)))
        var y = Math.max(0, Math.min(canvas.height - 1, Math.round((event.clientY - box.top) / ratio)))
        return 'm ' + flags + ' ' + x + ' ' + y
    }

    function moved() {
        if (next) send(next)
        next = null
    }
    canvas.addEventListener('pointermove', function (event) {
        if (!next) requestAnimationFrame(moved)
        next = mouse(MOVE, event)
    })
    canvas.addEventListener('pointerdown', function (event) {
        if (event.button > 2) return
        canvas.setPointerCapture(event.pointerId)
        canvas.focus()
        moved()
        send(mouse(BUTTONS[event.button] | DOWN, event))
        copied()
        event.preventDefault()
    })
    canvas.addEventListener('pointerup', function (event) {
        if (event.button > 2) return
        moved()
        send(mouse(BUTTONS[event.button], event))
    })
    canvas.addEventListener('contextmenu', function (event) { event.preventDefault() })
    var turned = 0
    canvas.addEventListener('wheel', function (event) {
        // 120: one notch. Touchpads send many small moves
        turned -= event.deltaY * (event.deltaMode ? 40 : 1)
        while (Math.abs(turned) >= 40) {
            var up = turned > 0
            send(mouse(0x0200 | (up ? 0x78 : 0x0100 | 0x88), event))
            turned += up ? -100 : 100
            if (up !== turned > 0) turned = 0
        }
        event.preventDefault()
    }, {passive: false})

    /* Keyboard. A letter is sent as it is, whatever the keyboard. With Ctrl,
       Alt or the Windows key, the key which has this letter on a US keyboard:
       it is the one the server knows */
    var KEYS = {Escape: 1, Backspace: 14, Tab: 15, Enter: 28, ControlLeft: 29, ShiftLeft: 42, ShiftRight: 54,
                AltLeft: 56, Space: 57, CapsLock: 58, F1: 59, F2: 60, F3: 61, F4: 62, F5: 63, F6: 64, F7: 65, F8: 66,
                F9: 67, F10: 68, F11: 87, F12: 88, NumLock: 0x145, ScrollLock: 70, NumpadEnter: 0x11c,
                ControlRight: 0x11d, NumpadDivide: 0x135, PrintScreen: 0x137, AltRight: 0x138, Home: 0x147,
                ArrowUp: 0x148, PageUp: 0x149, ArrowLeft: 0x14b, ArrowRight: 0x14d, End: 0x14f, ArrowDown: 0x150,
                PageDown: 0x151, Insert: 0x152, Delete: 0x153, MetaLeft: 0x15b, MetaRight: 0x15c, ContextMenu: 0x15d,
                Numpad7: 71, Numpad8: 72, Numpad9: 73, NumpadSubtract: 74, Numpad4: 75, Numpad5: 76, Numpad6: 77,
                NumpadAdd: 78, Numpad1: 79, Numpad2: 80, Numpad3: 81, Numpad0: 82, NumpadDecimal: 83,
                NumpadMultiply: 55}
    var US = {}
    ;['1234567890-=', 'qwertyuiop[]', 'asdfghjkl;\'`', '\\zxcvbnm,./'].forEach(function (row, i) {
        for (var k = 0; k < row.length; k++) US[row[k]] = [2, 16, 30, 43][i] + k
    })

    function key(code, down) {
        send('k ' + ((code & 0x100) | (down ? 0 : 0x8000)) + ' ' + (code & 0xff))
        if (down) pressed[code] = true
        else delete pressed[code]
    }

    function release() {
        Object.keys(pressed).forEach(function (code) { key(+code, false) })
    }

    function letters(text) {
        for (var i = 0; i < text.length; i++) send('u ' + text.charCodeAt(i))
    }
    var down = {} // key of the browser: what was sent for it
    canvas.addEventListener('keydown', function (event) {
        var letter = event.key.length === 1 || event.key.length === 2 && event.key.charCodeAt(0) >= 0xd800
        var altgr = event.getModifierState('AltGraph')
        var command = (event.ctrlKey || event.altKey || event.metaKey) && !altgr
        if (command && event.key.toLowerCase() === 'v' && event.ctrlKey && !event.altKey) return // see paste
        if (event.isComposing || event.key === 'Dead' || event.key === 'Process') return
        event.preventDefault()
        copied()
        if (letter && !command && event.code.slice(0, 6) !== 'Numpad') {
            if (altgr) { // Windows says Ctrl and Alt before
                key(0x1d, false)
                key(0x138, false)
            }
            return letters(event.key)
        }
        var code = letter && command ? US[event.key.toLowerCase()] || KEYS[event.code] : KEYS[event.code]
        if (letter && !code) return letters(event.key)
        // The numeric keypad without Num Lock: its arrows
        if (!letter && event.code.slice(0, 6) === 'Numpad' && KEYS[event.key]) code = KEYS[event.key]
        if (code) {
            down[event.code] = code
            key(code, true)
        }
    })
    canvas.addEventListener('keyup', function (event) {
        event.preventDefault()
        if (down[event.code]) key(down[event.code], false)
        delete down[event.code]
    })
    $(window).on('blur', release)
    canvas.addEventListener('compositionend', function (event) { letters(event.data || '') })

    /* Clipboard: only texts. Ctrl+V: the text goes first, then the keys */
    $(document).on('paste', function (event) {
        event.preventDefault()
        var text = event.originalEvent.clipboardData.getData('text/plain').replace(/\r?\n/g, '\r\n')
        if (text && text !== given) send('c ' + text)
        given = text
        setTimeout(function () {
            if (!pressed[0x1d] && !pressed[0x11d]) key(0x1d, true)
            key(0x2f, true)
            key(0x2f, false)
            release()
        }, 150)
    })

    // The browser may only accept it after a click or a key
    function copied() {
        if (clipboard === null || !navigator.clipboard) return
        var text = clipboard
        navigator.clipboard.writeText(text).then(function () {
            if (clipboard === text) clipboard = null
        }, function () {})
    }

    /* Connection */
    function ended(text) {
        socket = null
        started = false
        $('#opening').hide()
        $('#ended span').text(text)
        $('#ended').show()
    }

    // The ticket is asked at the last moment: it works once, for a few seconds
    function connect() {
        $('#ended').hide()
        $('#opening').show()
        $.post({url: '/ajax/webrdp/' + encodeURIComponent($(canvas).data('target')),
                headers: {'X-CSRFToken': $('meta[name=csrf-token]').attr('content')}})
        .done(function (ticket) {
            var some = false
            socket = new WebSocket(location.origin.replace(/^http/, 'ws') + '/webssh/desktop/' + ticket + '/' + size().join('/'))
            socket.binaryType = 'arraybuffer'
            socket.onmessage = function (event) {
                some = true
                waiting = waiting.then(function () { return show(event.data) }).catch(function (e) { console.error(e) })
            }
            socket.onclose = function (event) {
                waiting.then(function () {
                    ended(event.code === 4429 ? 'Too many windows are open, close some of them.' :
                          event.code === 4403 ? 'You can\'t open this server now.' :
                          some ? 'Session closed.' : 'The service of the desktops doesn\'t answer.')
                })
            }
        })
        .fail(function (request) {
            // Second factor too old, or session closed: this page asks for it
            if (request.status === 401) window.location.reload()
            else ended(request.status === 403 ? 'You can\'t access this server any more.' : 'PaSSHport doesn\'t answer.')
        })
    }
    $('#ended button').click(connect)
    connect()
})
