import unittest

from substack_archive.dom import Element, Text, parse, to_html


class ParseAndSerialise(unittest.TestCase):
    def test_round_trips_well_formed_markup(self):
        markup = '<p>Hello <em>there</em><br>world</p><ul><li>a</li><li>b</li></ul>'
        self.assertEqual(to_html(parse(markup)), markup)

    def test_escapes_text_and_attributes_on_output(self):
        root = parse('<a href="?a=1&amp;b=&quot;x&quot;">1 &lt; 2 &amp; 3</a>')
        link = root.find("a")
        self.assertEqual(link.get("href"), '?a=1&b="x"')
        self.assertEqual(link.text_content(), "1 < 2 & 3")
        self.assertEqual(to_html(root), '<a href="?a=1&amp;b=&quot;x&quot;">1 &lt; 2 &amp; 3</a>')

    def test_void_and_self_closing_elements_take_no_children(self):
        root = parse("<p><img src=a.png>after<br/>end</p><svg><path d='M0'/></svg>")
        paragraph = root.find("p")
        self.assertEqual([getattr(c, "tag", "#text") for c in paragraph.children], ["img", "#text", "br", "#text"])
        self.assertEqual(root.find("path").children, [])

    def test_tolerates_stray_and_missing_end_tags(self):
        root = parse("<div><p>one</span></p></section><p>two")
        self.assertEqual(to_html(root), "<div><p>one</p><p>two</p></div>")

    def test_valueless_attribute_is_kept(self):
        self.assertEqual(to_html(parse("<input disabled>")), '<input disabled="">')


class Queries(unittest.TestCase):
    def setUp(self):
        self.root = parse('<div class="a b"><p class="b">x</p><span><p>y</p></span></div><p>z</p>')

    def test_find_all_by_tag_and_class_in_document_order(self):
        self.assertEqual([p.text_content() for p in self.root.find_all("p")], ["x", "y", "z"])
        self.assertEqual([el.tag for el in self.root.find_all(cls="b")], ["div", "p"])
        self.assertIsNone(self.root.find("table"))

    def test_is_blank_ignores_whitespace_only(self):
        self.assertTrue(parse("<p> \n </p>").find("p").is_blank())
        self.assertFalse(parse("<p><br></p>").find("p").is_blank())


class Mutation(unittest.TestCase):
    def test_remove_and_unwrap(self):
        root = parse("<div><span>a<b>b</b></span><i>c</i></div>")
        root.find("i").remove()
        root.find("span").unwrap()
        self.assertEqual(to_html(root), "<div>a<b>b</b></div>")
        self.assertIs(root.find("b").parent, root.find("div"))

    def test_replace_with_own_descendant(self):
        root = parse("<a><div><img src=x></div></a><p>after</p>")
        link, img = root.find("a"), root.find("img")
        link.replace_with(img)
        self.assertEqual(to_html(root), '<img src="x"><p>after</p>')
        self.assertIs(img.parent, root)
        self.assertIsNone(link.parent)

    def test_replace_with_several_nodes_and_strings(self):
        root = parse("<p>a<span>x</span>c</p>")
        root.find("span").replace_with("b1", Element("b", {}, ["b2"]))
        self.assertEqual(to_html(root), "<p>ab1<b>b2</b>c</p>")

    def test_set_children_moves_nodes(self):
        root = parse("<a><div><img src=x><span>junk</span></div></a>")
        root.find("a").set_children([root.find("img")])
        self.assertEqual(to_html(root), '<a><img src="x"></a>')

    def test_mutating_while_iterating_find_all(self):
        root = parse("<div><b>1</b><b>2</b><b>3</b></div>")
        for b in root.find_all("b"):
            b.replace_with(Text(b.text_content() + ";"))
        self.assertEqual(to_html(root), "<div>1;2;3;</div>")


if __name__ == "__main__":
    unittest.main()
