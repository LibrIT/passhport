// Dashboard: figures under the mouse
$(function () {
    var board = $('.board').css('position', 'relative'), tip = $('<div class="tip" aria-hidden="true">').hide().appendTo(board)
    board.on('mouseenter', '[data-tip]', function () {
        var place = this.getBoundingClientRect(), all = board[0].getBoundingClientRect()
        tip.text($(this).attr('data-tip')).show()
        // Inside the page
        var half = tip.outerWidth() / 2 + 4, middle = place.left + place.width / 2 - all.left
        tip.css({left: Math.min(Math.max(middle, half), all.width - half), top: place.top - all.top - 4})
    }).on('mouseleave', '[data-tip]', function () { tip.hide() })
})
