// Tooltip of the "Connections per day" columns (mouse and keyboard)
$(function() {
    var columns = document.getElementById('perday');
    if (!columns) { return; }
    var tip = document.createElement('div');
    tip.className = 'tip';
    tip.hidden = true;
    columns.parentNode.appendChild(tip);

    function show(event) {
        var slot = event.target.closest('.slot');
        if (!slot) { return; }
        tip.textContent = slot.dataset.count + ' on ' + slot.dataset.day;
        tip.hidden = false;
        // Kept inside the plot
        var middle = slot.offsetLeft + slot.offsetWidth / 2;
        var half = tip.offsetWidth / 2;
        tip.style.left = Math.min(Math.max(middle, half),
                                  columns.parentNode.offsetWidth - half) + 'px';
    }
    function hide() { tip.hidden = true; }
    columns.addEventListener('mouseover', show);
    columns.addEventListener('focusin', show);
    columns.addEventListener('mouseleave', hide);
    columns.addEventListener('focusout', hide);
});
