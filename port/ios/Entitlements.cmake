# Entitlement plist helpers shared by every generated entitlements file (iCloud, multicast, the native Mac app), so
# their keys merge one way

# The key and value text inside a flat entitlements plist's dict
function(halo_entitlement_keys out_var file)
    file(READ "${file}" text)
    string(REGEX REPLACE "^.*<dict>(.*)</dict>.*$" "\\1" keys "${text}")
    set(${out_var} "${keys}" PARENT_SCOPE)
endfunction()

# The multicast entitlement (broadcast LAN discovery) added to a copy of base_file, or alone when there is none.
# Apple grants it per team, so it is never in a checked-in file: another team's build must still sign
function(halo_multicast_entitlements output base_file)
    set(keys "\n")
    if(base_file)
        halo_entitlement_keys(keys "${base_file}")
    endif()
    file(WRITE "${output}" "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
        "<!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">\n"
        "<plist version=\"1.0\">\n<dict>${keys}\t<key>com.apple.developer.networking.multicast</key>\n\t<true/>\n"
        "</dict>\n</plist>\n")
endfunction()
