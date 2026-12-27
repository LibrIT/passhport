$(document).ready(function () {
    function sleep(ms) {
          return new Promise(resolve => setTimeout(resolve, ms));
    }

    // Api calls
    async function apicall() {
        addurl = '/ajax/addrm/add/target/user'
        var pathArray = window.location.pathname.split( '/' );
        var targetname = decodeURIComponent(pathArray[pathArray.length -1]);
        toadd = typedNames('inputadduser')
        var failed = "Error during the process for this users: "

        // Action on items to add
        toadd.map( function(item) {
            $.ajax({
                url: addurl,
                type: 'post',
                data: Object.assign({"username" : item, "targetname": targetname}, passhportExpires.field('#expiresadduser')),
                error: function(XMLHttpRequest, textStatus, errorThrown) {
                    attachFailed(failed + item, XMLHttpRequest);
                }
            })
        })
        // Refresh datatables on apicall
        await sleep(100)
        $('#attachedusers').DataTable().ajax.reload(null, false);
    }


    // Add when clicking add button
    $(document).on( 'click', '#adduser', function () {
        apicall();
    })  


    // Add when pressing enter
    $('#inputadduser').keypress(function(event){
        var keycode = (event.keyCode ? event.keyCode : event.which);
        if(keycode == '13'){
            apicall()
        }
    })
});
