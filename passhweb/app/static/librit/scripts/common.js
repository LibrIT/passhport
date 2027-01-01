// tooltip mouseover
$(document).ready(function(){
    $('[data-toggle="tooltip"]').tooltip();   
});

//Flash message fade out. The others stay: errors, code of a new user
$(document).ready(function(){
    setTimeout(function() {
        $('.alert-success[id=flashmessage]').fadeOut('fast');
    }, 10000); // <-- time in milliseconds
});

// Names typed in a field, with commas
function typedNames(id) {
    return document.getElementById(id).value.split(",")
        .map(name => name.trim()).filter(name => name);
}
