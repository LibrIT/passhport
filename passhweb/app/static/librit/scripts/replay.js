// Replay of a session: asciinema-player reads the two files of "script"
$(document).ready(function () {
    var place = document.getElementById('replay')
    var url = '/sessions/' + place.dataset.session + '/'
    var player = null
    var files = null
    var MINIMUM = 14

    // Read once: a change of speed doesn't download the session again
    function load() {
        return Promise.all(['timing', 'output'].map(function (part) {
            return fetch(url + part, {cache: 'no-store'}).then(function (r) {
                if (!r.ok || r.redirected) throw new Error(r.status)
                return r.arrayBuffer()
            })
        }))
    }

    // Size of the text in pixels, 0: the terminal takes the whole width.
    // Automatic: whole width, unless the text would be too small to be read
    function textsize() {
        var size = $('#size').val()
        if (size !== 'auto') return Number(size)
        var header = new TextDecoder().decode(files[1].slice(0, 2000)).split('\n')[0]
        var columns = (header.match(/COLUMNS="(\d+)"/) || [0, 80])[1]
        return place.parentNode.clientWidth / columns / 0.6 < MINIMUM ? MINIMUM : 0
    }

    // Visible part of a player larger than the page, for its buttons
    function follow() {
        var box = place.parentNode
        box.style.setProperty('--left', box.scrollLeft + 'px')
        box.style.setProperty('--visible', box.clientWidth + 'px')
    }
    place.parentNode.addEventListener('scroll', follow)
    new ResizeObserver(follow).observe(place.parentNode)

    function show(start, play) {
        if (player) player.dispose()
        var size = textsize()
        $(place).css('width', size ? 'max-content' : '100%')
        player = AsciinemaPlayer.create({
            data: function () { return files.map(function (f) { return new Response(f) }) },
            parser: 'typescript'
        }, place, {
            speed: Number($('#speed').val()),
            idleTimeLimit: $('#idle').prop('checked') ? 2 : undefined,
            startAt: start,
            autoPlay: play,
            preload: true,
            fit: size ? false : 'width',
            terminalFontSize: size ? size + 'px' : undefined,
            controls: true
        })
    }

    // The last size chosen in this browser
    try {
        var last = localStorage.getItem('replaysize')
        if ($('#size option').filter(function () { return this.value === last }).length) $('#size').val(last)
    } catch (e) {}

    load().then(function (f) {
        files = f
        show(0, true)
        $('#speed, #size').change(function () {
            try { localStorage.setItem('replaysize', $('#size').val()) } catch (e) {}
            Promise.resolve(player.getCurrentTime()).then(function (t) { show(t || 0, true) })
        })
        // The times are not the same any more: from the beginning
        $('#idle').change(function () { show(0, true) })
    }).catch(function () {
        $(place).addClass('alert alert-warning').text('The recording cannot be read.')
    })
})
