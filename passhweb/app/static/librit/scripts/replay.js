// Replay of a session: asciinema-player reads the two files of "script"
$(document).ready(function () {
    var place = document.getElementById('replay')
    var url = '/sessions/' + place.dataset.session + '/'
    var player = null
    var files = null
    var MINIMUM = 14
    var IDLE = 2 // seconds kept of an idle time
    var times = [] // [real seconds, seconds in the player] of every output
    var started = null

    // Read once: a change of speed doesn't download the session again
    function load() {
        return Promise.all(['timing', 'output'].map(function (part) {
            return fetch(url + part + (place.dataset.part && '?part=' + place.dataset.part), {cache: 'no-store'}).then(function (r) {
                if (!r.ok || r.redirected) throw new Error(r.status)
                return r.arrayBuffer()
            })
        })).then(function (read) {
            read[1] = limited(read[1])
            return read
        })
    }

    // The size of the terminal is the one the user gave: with thousands of
    // columns, the page would never answer again
    function limited(output) {
        var bytes = new Uint8Array(output), end = bytes.indexOf(10) + 1
        var first = new TextDecoder().decode(bytes.subarray(0, end))
        var small = first.replace(/(COLUMNS|LINES)="(\d+)"/g, function (all, name, size) {
            return name + '="' + Math.min(size, name === 'LINES' ? 300 : 500) + '"'
        })
        if (small === first) return output
        return new Blob([small, bytes.subarray(end)]).arrayBuffer()
    }

    // The player shortens the idle times: where is it in the real session?
    function readtimes() {
        var skip = $('#idle').prop('checked')
        var real = 0, shown = 0
        times = [[0, 0]]
        new TextDecoder().decode(files[0]).split('\n').forEach(function (line) {
            var fields = line.split(' ')
            var delay = parseFloat(fields[fields.length > 2 ? 1 : 0])
            if (isNaN(delay)) return
            real += delay
            shown += skip ? Math.min(delay, IDLE) : delay
            times.push([real, shown])
        })
    }

    // Last output shown, seconds since it, and real seconds since the beginning
    function position() {
        var t = (player && player.getCurrentTime()) || 0
        var low = 0, high = times.length - 1
        while (low < high) {
            var middle = Math.ceil((low + high) / 2)
            if (times[middle][1] <= t) low = middle
            else high = middle - 1
        }
        var last = times[low], next = times[low + 1]
        var since = next ? t - last[1] : 0
        return {output: last[0], since: since,
                real: last[0] + (since && since * (next[0] - last[0]) / (next[1] - last[1]))}
    }

    // Date and time of the bastion, written by "script" in the first line
    function clock() {
        if (!started) return
        var now = new Date(started + position().real * 1000)
        $('#clock').text(now.toISOString().slice(0, 19).replace('T', ' '))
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
        readtimes()
        var size = textsize()
        $(place).css('width', size ? 'max-content' : '100%')
        player = AsciinemaPlayer.create({
            data: function () { return files.map(function (f) { return new Response(f) }) },
            parser: 'typescript'
        }, place, {
            speed: Number($('#speed').val()),
            idleTimeLimit: $('#idle').prop('checked') ? IDLE : undefined,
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
        var header = new TextDecoder().decode(files[1].slice(0, 200))
        var date = header.match(/^Script started on (\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d)/)
        if (date) started = Date.parse(date[1] + 'T' + date[2] + 'Z')
        // From a search: a little before the text
        show(Math.max(Number(place.dataset.at) - 2, 0), true)
        setInterval(clock, 200)
        $('#speed, #size, #idle').change(function () {
            try { localStorage.setItem('replaysize', $('#size').val()) } catch (e) {}
            // The player wants the real time
            var p = position()
            show(p.output + Math.min(p.since, IDLE), true)
        })
    }).catch(function () {
        $(place).addClass('alert alert-warning').text('The recording cannot be read.')
    })
})
