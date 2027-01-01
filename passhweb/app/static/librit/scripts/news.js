// What's new: a list, then bubbles on the real pages. The one which is running
// follows the user from page to page (sessionStorage), and stops if they go
// somewhere else
$(function () {
    var pill = $('#newspill'), shown = $(), timer = null, running = null, place = null
    var hexagon = '<span class="hexagon"><svg viewBox="0 0 48 48" aria-hidden="true"><path d="M24 2l19 11v22L24 46 5 35V13z"/></svg></span>'

    function send(action, key) { return $.post('/ajax/news/' + action, {key: key || ''}) }
    function button(text, name, click) { return $('<button type="button">').text(text).addClass(name).click(click) }
    function keep() {
        try {
            if (running) sessionStorage.setItem('news', JSON.stringify(running))
            else sessionStorage.removeItem('news')
        } catch (e) {}
    }
    // The veil alone, between two bubbles: a page without it would flash
    function veil(on) { $('html').toggleClass('veiled', on) }
    function clear() {
        veil(false)
        clearTimeout(timer)
        shown.remove()
        shown = $()
        place = null
    }
    function stop() {
        clear()
        running = null
        keep()
    }

    // The list
    function list() {
        stop()
        $.getJSON('/ajax/news').done(function (news) {
            clear()
            var left = news.items.filter(function (i) { return !news.done.includes(i.key) })
            var box = $('<div class="news-list" role="dialog" aria-label="What\'s new">').append($('<h2>').text('What\'s new'))
            news.items.forEach(function (item) {
                box.append($('<button type="button">').text(item.title).toggleClass('first', item === left[0])
                    .append(news.done.includes(item.key) ? '<span class="seen">Done</span>' : '')
                    .click(function () { start(item) }))
            })
            if (left.length && !pill.prop('hidden')) box.append(button('Not now', 'later', function () {
                stop()
                pill.prop('hidden', true)
                send('hide')
            }))
            shown = box.appendTo('body')
            box.find(left.length ? '.first' : 'button').first().focus()
        })
    }
    function start(item) {
        running = {item: item, step: 0, user: $('.user-menu .dropdown-toggle span').text()}
        go()
    }

    // One step: on its page
    function here(page) {
        var to = new URL(page, location.href)
        return to.pathname.replace(/^\/$/, '/index') === location.pathname.replace(/^\/$/, '/index') &&
               (!to.search || to.search === location.search)
    }
    function go() {
        var step = running.item.steps[running.step], hash = step.page.split('#')[1]
        clear()
        veil(true)
        keep()
        if (!here(step.page)) return location.assign(step.page)
        if (hash && location.hash !== '#' + hash) location.hash = hash
        // Once the scripts of the page are ready
        setTimeout(show, 150)
    }
    function find(step) {
        for (var i = 0; i < step.on.length; i++) {
            var found = $(step.on[i]).filter(':visible').first()
            if (found.length) return found
        }
        return $()
    }
    function show() {
        if (!running) return veil(false)
        var steps = running.item.steps, step = steps[running.step], last = running.step === steps.length - 1
        if (step.click && $(step.click).attr('aria-expanded') !== 'true') $(step.click).click()
        var title = $('<strong>').text(step.title)
        var line = $('<div class="do">')
        if (step.wait) line.append('<span class="dot"></span>', $('<span>').text(step.wait === 'config' ? 'Waiting for your command' : 'Waiting for you'))
        else line.append(button(step.done ? 'Done' : last ? 'Finish' : 'Next', 'next', next),
                         steps.length > 1 ? $('<span>').text(running.step + 1 + ' of ' + steps.length) : '')
        if (running.step) line.append(button('Back', 'back', function () { running.step--; go() }))
        line.append(button('Close', 'close', stop))
        place = find(step)
        shown = $('<div class="news-hole">').add($('<div class="news-bubble" role="dialog">').attr('aria-label', step.title)
            .append(title, $('<div>').text(step.text), line)).appendTo('body')
        if (place.length) place[0].scrollIntoView({block: place.outerHeight() > innerHeight - 240 ? 'start' : 'center'})
        put()
        veil(false)
        line.find('button').first().trigger('focus', {preventScroll: true})
        if (step.wait) send('wait', step.wait).done(look)
        if (!window.konami) $.getScript('/static/librit/scripts/konami.js')
    }
    // Around what it shows, below or above
    function put() {
        if (!place) return
        var hole = shown.filter('.news-hole'), bubble = shown.filter('.news-bubble')
        if (!hole.length) return
        var width = document.documentElement.clientWidth, high = bubble.outerHeight()
        if (!place.length) {
            hole.addClass('none').css({left: -9, top: -9, width: 1, height: 1})
            return bubble.css({left: (width - bubble.outerWidth()) / 2, top: scrollY + 160})
        }
        var r = place[0].getBoundingClientRect(), left = Math.max(r.left - 7, 3), top = r.top - 7
        // Something very high: its beginning is enough
        var height = Math.min(r.height + 14, Math.max(innerHeight - high - 110, 90))
        hole.css({left: left + scrollX, top: top + scrollY, width: Math.min(r.right + 7, width - 3) - left, height: height})
        var under = top + height + 14
        if (under + high > innerHeight && top - high - 14 > 0) under = top - high - 14
        bubble.css({left: Math.max(10, Math.min(left, width - bubble.outerWidth() - 10)) + scrollX, top: under + scrollY})
    }
    function look() {
        if (!running || !running.item.steps[running.step].wait) return
        clearTimeout(timer)
        var asked = running.step
        $.getJSON('/ajax/news/seen').done(function (answer) {
            if (running && running.step === asked && answer.seen) next()
        }).always(function () {
            clearTimeout(timer)
            timer = setTimeout(look, 2000)
        })
    }
    function next() {
        if (++running.step < running.item.steps.length) return go()
        var item = running.item
        stop()
        send('done', item.key).done(function (gained) { won(item.badge, gained, item.icon) })
    }
    // The achievements, the themes and the pill are up to date
    function reload() { location.reload() }
    function dialog(name, box, click) {
        clear()
        shown = $('<div class="news-hole none">').css({left: -9, top: -9, width: 1, height: 1})
            .add($('<div class="news-won" role="dialog">').attr('aria-label', name)
                .append(box, button('Continue', 'next', click))).appendTo('body')
        shown.find('.next').focus()
    }
    function won(name, gained, icon) {
        var badge = $(hexagon).append($('<i class="fa" aria-hidden="true">').addClass('fa-' + (icon || 'star')))
        dialog(name, [badge, $('<strong>').text(name), $('<p>').text('Well done.')], function () {
            gained.rank ? promoted(gained) : reload()
        })
    }
    // A new rank: its badge, and what it opens
    function promoted(gained) {
        var image = '/static/librit/ranks/' + gained.rank.toLowerCase() + '.svg', themes = $('<div class="opened">')
        gained.themes.forEach(function (theme) {
            var c = theme[2]
            themes.append(button('', 'theme', function () { send('theme', theme[0]).done(reload) }).append(
                $('<i>').css('background', 'linear-gradient(90deg, ' + c[0] + ' 40%, ' + c[1] + ' 40% 72%, ' + c[2] + ' 72%)'),
                $('<span>').text('Use ' + theme[1])))
        })
        dialog(gained.rank, [
            $('<div class="emblem">').append($('<img alt="">').attr('src', image),
                $('<span class="shine">').css({maskImage: 'url(' + image + ')', webkitMaskImage: 'url(' + image + ')'})),
            $('<strong>').text(gained.rank)].concat(themes.children().length ?
            [$('<p>').text(gained.themes.length > 1 ? 'New themes unlocked' : 'New theme unlocked'), themes] : []), reload)
        shown.filter('.news-won').addClass('promoted ' + gained.rank.toLowerCase())
    }
    $(document).on('konami', function () {
        if (!running) return
        stop()
        send('done', 'konami').done(function () {
            send('theme', 'phosphor').done(function () { won('30 lives', {}, 'gamepad') })
        })
    })

    pill.click(function () { shown.is('.news-list') ? stop() : list() })
    $(document).keydown(function (event) { if (event.key === 'Escape' && shown.length) stop() })
        .click(function (event) {
            if (shown.is('.news-list') && !$(event.target).closest('.news-list, #newspill').length) stop()
        })
    $(window).on('resize', put)
    addEventListener('scroll', put, true)

    // Page of the user
    $('#achievements').on('click', '[data-news]', function () {
        var key = $(this).data('news')
        $.getJSON('/ajax/news').done(function (news) {
            var item = news.items.find(function (i) { return i.key === key })
            if (item) start(item)
        })
    }).on('click', '[data-choice]', function () {
        send('theme', $(this).data('choice')).done(function () { location.reload() })
    }).on('click', '#menutheme', function () {
        send('menu', $(this).attr('aria-pressed') === 'true' ? 'off' : 'on').done(function () { location.reload() })
    })

    // "Back" of the browser shows the page as it was left: under the veil
    addEventListener('pageshow', function (event) { if (event.persisted) stop() })

    // Go on after a change of page. Another tab of the same user doesn't
    try { running = JSON.parse(sessionStorage.getItem('news')) } catch (e) {}
    if (running && (running.user !== $('.user-menu .dropdown-toggle span').text() || !here(running.item.steps[running.step].page))) stop()
    if (running) setTimeout(show, 150)
    else if (pill.data('start') && here('/index')) {
        // Somebody who just arrived: only once
        send('start')
        $.getJSON('/ajax/news').done(function (news) { if (news.items.length) start(news.items[0]) })
    }
})
