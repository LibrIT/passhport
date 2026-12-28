// "Your access ends at 19:00", during the last 15 minutes
$(document).ready(function () {
    var target = $('[data-target]').first().data('target') || ''
    var text = $('<span>'), closed = false
    var box = $('<div role="alert">').css({position: 'fixed', top: '12px', left: '50%', transform: 'translateX(-50%)',
                                           zIndex: 2000, maxWidth: '90vw', padding: '10px 18px', borderRadius: '8px', background: '#ffc107',
                                           color: '#222', font: '15px sans-serif', boxShadow: '0 2px 12px rgba(0, 0, 0, .4)'})
        .append(text, $('<button type="button" aria-label="Close">&times;</button>')
            .css({marginLeft: '12px', padding: 0, border: 0, background: 'none', font: 'bold 18px sans-serif', cursor: 'pointer'})
            .click(function () { closed = true; box.hide() }))
        .hide().appendTo('body')

    function check() {
        $.getJSON('/ajax/timeleft', {target: String(target)}).done(function (left) {
            if (left.minutes === null || closed || left.minutes > 15) box.hide()
            else text.text('Your access ends at ' + left.at + (left.minutes > 0 ? ', in ' + left.minutes + ' min' : '') +
                          ': what is open will be closed.') && box.show()
        })
    }
    check()
    setInterval(check, 60000)
})
