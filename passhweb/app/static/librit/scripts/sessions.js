$(document).ready(function () {
    $('.disconnect').click(function () {
        var button = $(this)
        bootbox.confirm({
            message: $('<div>').text('Disconnect ' + button.data('name') + '?').html(),
            callback: function (yes) {
                if (!yes) return
                button.prop('disabled', true)
                $.post(button.data('url')).done(function () { window.location.reload() }).fail(function (r) {
                    button.prop('disabled', false)
                    bootbox.alert($('<div>').text(r.responseText || 'PaSSHport doesn\'t answer').html())
                })
            }
        })
    })

    // Text on the screen: the recordings of a target are read in several calls
    var BIG = 200e6 // bytes
    var LINES = 200 // then it waits for a click
    var search = 0 // number of the current search
    function size(bytes) {
        return bytes < 1e9 ? Math.ceil(bytes / 1e6) + ' MB' : (bytes / 1e9).toFixed(1) + ' GB'
    }
    function button(text, action) {
        $('#next').toggle(!!text).text(text).off('click').on('click', action)
    }
    $('#closesearch').click(function () {
        search++
        $('#found').prop('hidden', true)
        $('#list').show()
    })
    $('#filters').submit(function (event) {
        var text = $('#text').val()
        if (!text.trim()) return
        event.preventDefault()
        var number = ++search
        var filters = $(this).serialize()
        var rows = $('#found tbody').empty()
        var read = 0, lines = 0, total = 0
        var pause = LINES
        var slow = false
        var ignorecase = $('#ignorecase').prop('checked') ? 1 : 0

        function say(message) { $('#progress').text(message) }
        function call(data, then) {
            $.post('/ajax/sessions/search', filters + '&' + $.param(data), null, 'json').done(function (answer) {
                if (number === search) then(answer)
            }).fail(function (r) {
                if (number !== search) return
                if (r.status === 401) {
                    window.location = '/login/again?next=' + encodeURIComponent('/sessions')
                    return
                }
                say(r.status === 417 ? r.responseText : 'The search failed: reload the page.')
                button('')
            })
        }
        function row(f) {
            var d = f.start
            var date = d.slice(0, 4) + '-' + d.slice(4, 6) + '-' + d.slice(6, 8) + ' ' + d.slice(9, 11) + ':' + d.slice(11, 13)
            var link = $('<a class="act small" target="_blank" rel="noopener"><i class="fa fa-play"></i> Replay</a>')
                .attr('href', '/sessions/' + f.session + '?place=' + f.place)
            rows.append($('<tr>').append($('<td class="line">').text(date),
                $('#found').data('people') ? $('<td>').text(f.user) : '',
                $('<td>').append($('<code>').text(f.line)), $('<td class="do">').append(link)))
        }
        function next(from) {
            call($.extend({text: text, ignorecase: ignorecase}, from), function (answer) {
                answer.found.forEach(row)
                lines += answer.found.length
                read += answer.read
                slow = slow || answer.slow
                var count = lines + (lines > 1 ? ' lines' : ' line')
                if (!answer.next) {
                    say((lines ? count + ' found.' : 'Nothing found.') + (slow ? ' Some pieces were not searched: this expression is too slow, make it simpler.' : ''))
                    button('')
                } else if (lines >= pause) {
                    pause += LINES
                    say(count + ' found, ' + size(read) + ' of ' + size(total) + ' read.')
                    button('Continue', function () { start(answer.next) })
                } else {
                    say(count + ' found, ' + size(read) + ' of ' + size(total) + ' read...')
                    next(answer.next)
                }
            })
        }
        function start(from) {
            button('Stop', function () {
                search++
                say('Stopped: ' + lines + ' found, ' + size(read) + ' of ' + size(total) + ' read.')
                button('')
            })
            next(from)
        }
        $('#list').hide()
        $('#found').prop('hidden', false)
        say('Searching...')
        button('')
        call({}, function (answer) {
            total = answer.size
            if (!answer.sessions) return say('No recording for this target on this bastion.')
            if (total < BIG) return start({})
            say(size(total) + ' to read on ' + answer.target + ': it takes a while. Dates make it shorter.')
            button('Search anyway', function () { say('Searching...'); start({}) })
        })
    })
})
