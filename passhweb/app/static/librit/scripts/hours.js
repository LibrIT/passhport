// Hours of a user: a week to paint with the mouse. It writes the text which is
// sent, "mon-fri 08:00-19:00, sat 09:00-12:00" (see models_mod/hours.py of
// passhportd)
var HOURS_DAYS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun']

// Text -> 7 days of 1440 minutes (true: allowed), null if it is not well written
function hoursRead(text) {
    var week = HOURS_DAYS.map(function () { return new Array(1440).fill(false) })
    var parts = text.toLowerCase().split(',')
    for (var i = 0; i < parts.length; i++) {
        var part = parts[i].trim().replace(/\s+/g, ' ').replace(/ ?- ?/g, '-')
        var found = /^(?:([a-z]{3})(?:-([a-z]{3}))? )?(\d{1,2}):([0-5]\d)-(\d{1,2}):([0-5]\d)$/.exec(part)
        if (!found) return null
        var first = found[1] ? HOURS_DAYS.indexOf(found[1]) : 0
        var last = found[1] ? HOURS_DAYS.indexOf(found[2] || found[1]) : 6
        var start = found[3] * 60 + +found[4], end = found[5] * 60 + +found[6]
        if (first < 0 || last < 0 || start === end || start >= 1440 || end > 1440) return null
        for (var n = 0; n <= (last - first + 7) % 7; n++) {
            var day = (first + n) % 7
            // "22:00-06:00" ends the day after
            week[day].fill(true, start, end > start ? end : 1440)
            if (end < start) week[(day + 1) % 7].fill(true, 0, end)
        }
    }
    return week
}

function hoursWrite(week) {
    function time(m) { return ('0' + Math.floor(m / 60)).slice(-2) + ':' + ('0' + m % 60).slice(-2) }
    var days = week.map(function (minutes) {
        var ranges = [], start = -1
        for (var m = 0; m <= 1440; m++) {
            var open = m < 1440 && minutes[m]
            if (open && start < 0) start = m
            if (!open && start >= 0) { ranges.push(time(start) + '-' + time(m)); start = -1 }
        }
        return ranges
    })
    var parts = []
    for (var first = 0; first < 7; first++) {
        var last = first
        while (last < 6 && days[last + 1].join() === days[first].join()) last++
        var name = last - first === 6 ? '' : HOURS_DAYS[first] + (last > first ? '-' + HOURS_DAYS[last] : '') + ' '
        days[first].forEach(function (range) { parts.push(name + range) })
        first = last
    }
    return parts.join(', ')
}

if (typeof $ !== 'undefined') $(document).ready(function () {
    var input = $('#login_hours'), box = $('#hoursbox'), choice = $('#hourschoice input')
    if (!input.length) return
    var locked = input.prop('disabled'), week
    var grid = $('#hoursgrid').toggleClass('locked', locked), cells = [], from = null, before, value

    function two(n) { return ('0' + n).slice(-2) }

    var line = $('<div class="line">').append('<span class="day">')
    for (var h = 0; h < 24; h++) line.append($('<span class="hour">').text(h % 2 ? '' : h))
    grid.append(line)
    HOURS_DAYS.forEach(function (day, d) {
        line = $('<div class="line">').append($('<span class="day">').text(day[0].toUpperCase() + day.slice(1)))
        cells.push([])
        for (var h = 0; h < 24; h++) {
            cells[d].push($('<span class="cell">').attr({'data-d': d, 'data-h': h, title: day + ' ' + two(h) + ':00-' + two(h + 1) + ':00'}))
            line.append(cells[d][h])
        }
        grid.append(line)
    })

    function show() {
        cells.forEach(function (line, d) {
            line.forEach(function (cell, h) {
                var open = week[d].slice(h * 60, h * 60 + 60).filter(Boolean).length
                cell.toggleClass('on', open === 60).toggleClass('part', open > 0 && open < 60)
            })
        })
    }

    function only() { return choice.filter(':checked').val() === 'only' }

    function check() {
        var text = input.val().trim()
        box.prop('hidden', !only())
        // Empty means always: never by mistake
        input[0].setCustomValidity(!only() ? '' : !text ? 'Choose at least one hour' :
            hoursRead(text) ? '' : 'Not understood. Example: mon-fri 08:00-19:00, sat 09:00-12:00')
    }

    function paint(to) {
        week = before.map(function (minutes) { return minutes.slice() })
        for (var d = Math.min(from.d, to.d); d <= Math.max(from.d, to.d); d++) {
            week[d].fill(value, Math.min(from.h, to.h) * 60, Math.max(from.h, to.h) * 60 + 60)
        }
        input.val(hoursWrite(week)).trigger('hours')
        show()
        check()
    }

    function under(event) {
        var cell = $(document.elementFromPoint(event.clientX, event.clientY)).closest('#hoursgrid .cell')
        return cell.length ? {d: +cell.attr('data-d'), h: +cell.attr('data-h')} : null
    }

    if (!locked) {
        grid.on('pointerdown', function (event) {
            var cell = under(event)
            if (!cell || event.button) return
            event.preventDefault()
            from = cell
            before = week
            value = !cells[cell.d][cell.h].hasClass('on')
            paint(cell)
        })
        $(document).on('pointermove', function (event) {
            var cell = from && under(event)
            if (cell) paint(cell)
        }).on('pointerup pointercancel', function () { from = null })
    }
    input.on('input', function () {
        var typed = hoursRead(input.val())
        if (typed) { week = typed; show() }
        check()
    })
    choice.change(function () {
        input.val(only() ? hoursWrite(week) : '')
        check()
    })
    function start() {
        week = hoursRead(input.val()) || hoursRead('mon-fri 08:00-19:00')
        choice.filter('[value=' + (input.val() ? 'only' : 'always') + ']').prop('checked', true)
        show()
        check()
    }
    input.on('undo', start)
    start()
})
