// Replay of a session: asciinema-player reads the two files of "script"
$(document).ready(function () {
    var place = document.getElementById('replay')
    var url = '/sessions/' + place.dataset.session + '/'
    var player = null
    var files = null

    // Read once: a change of speed doesn't download the session again
    function load() {
        return Promise.all(['timing', 'output'].map(function (part) {
            return fetch(url + part, {cache: 'no-store'}).then(function (r) {
                if (!r.ok || r.redirected) throw new Error(r.status)
                return r.arrayBuffer()
            })
        }))
    }

    function show(start, play) {
        if (player) player.dispose()
        player = AsciinemaPlayer.create({
            data: function () { return files.map(function (f) { return new Response(f) }) },
            parser: 'typescript'
        }, place, {
            speed: Number($('#speed').val()),
            idleTimeLimit: $('#idle').prop('checked') ? 2 : undefined,
            startAt: start,
            autoPlay: play,
            preload: true,
            fit: 'both',
            controls: true
        })
    }

    load().then(function (f) {
        files = f
        show(0, true)
        $('#speed').change(function () {
            Promise.resolve(player.getCurrentTime()).then(function (t) { show(t || 0, true) })
        })
        // The times are not the same any more: from the beginning
        $('#idle').change(function () { show(0, true) })
    }).catch(function () {
        $(place).addClass('alert alert-warning').text('The recording cannot be read.')
    })
})
