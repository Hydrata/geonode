#########################################################################
#
# Copyright (C) 2016 OSGeo
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <http://www.gnu.org/licenses/>.
#
#########################################################################
import logging
import xml.etree.ElementTree as ET
from urllib.parse import quote

from django.db.models import Q
from django.template.loader import get_template
from django.test import RequestFactory
from django.http.response import Http404
from django.core.exceptions import PermissionDenied
from geonode.layers.models import Dataset
from geonode.catalogue import get_catalogue
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser

from geonode.base.models import Thesaurus, ThesaurusKeyword, ThesaurusKeywordLabel
from geonode.tests.base import GeoNodeBaseTestSupport
from geonode.catalogue.models import catalogue_post_save

from geonode.catalogue.views import csw_global_dispatch, resolve_uuid
from geonode.layers.populate_datasets_data import create_dataset_data

from geonode.base.populate_test_data import all_public, create_models, remove_models, create_single_dataset

logger = logging.getLogger(__name__)


class CatalogueTest(GeoNodeBaseTestSupport):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_models(type=cls.get_type, integration=cls.get_integration)
        all_public()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        remove_models(cls.get_obj_ids, type=cls.get_type, integration=cls.get_integration)

    def setUp(self):
        super().setUp()
        self.request = self.__request_factory_single(123)
        create_dataset_data()
        self.user = "admin"
        self.passwd = "admin"

    def test_get_catalog(self):
        """Tests the get_catalogue function works."""
        c = get_catalogue()
        self.assertIsNotNone(c)

    def test_update_metadata_records(self):
        dataset = Dataset.objects.first()
        self.assertIsNotNone(dataset)
        dataset.abstract = "<p>Test HTML abstract</p>"
        dataset.save()
        self.assertEqual(dataset.abstract, "<p>Test HTML abstract</p>")
        self.assertEqual(dataset.raw_abstract, "Test HTML abstract")
        # refresh catalogue metadata records
        catalogue_post_save(instance=dataset, sender=dataset.__class__)
        # get all records
        csw = get_catalogue()
        record = csw.get_record(dataset.uuid)
        self.assertIsNotNone(record)
        self.assertEqual(record.identification[0].title, dataset.title)
        self.assertEqual(record.identification[0].abstract, dataset.raw_abstract)
        if len(record.identification[0].otherconstraints) > 0:
            self.assertEqual(record.identification[0].otherconstraints[0], dataset.raw_constraints_other)

    def test_given_a_simple_request_should_return_200(self):
        actual = csw_global_dispatch(self.request)
        self.assertEqual(200, actual.status_code)

    def test_given_a_request_for_a_single_dataset_should_return_single_value_in_xml_without_dataset_filter(self):
        dataset = Dataset.objects.first()
        request = self.__request_factory_single(dataset.uuid)
        response = csw_global_dispatch(request)
        root = ET.fromstring(response.content)
        actual = len(list(root))
        self.assertEqual(1, actual)

    def test_given_a_request_for_a_single_dataset_should_return_empty_value_in_xml_with_dataset_filter(self):
        dataset = Dataset.objects.first()
        request = self.__request_factory_single(dataset.uuid)
        response = csw_global_dispatch(request, self.dataset_filter)
        root = ET.fromstring(response.content)
        actual = len(list(root))
        self.assertEqual(0, actual)

    def test_given_a_request_for_multiple_dataset_should_return_empty_value_in_xml_with_dataset_filter(self):
        request = self.__request_factory_multiple()
        response = csw_global_dispatch(request, self.dataset_filter)
        root = ET.fromstring(response.content)
        actual = root.find("{http://www.opengis.net/cat/csw/2.0.2}SearchResults").attrib["numberOfRecordsReturned"]
        self.assertEqual(0, int(actual))

    def test_given_a_request_for_multiple_dataset_should_return_multiple_value_in_xml_with_dataset_filter(self):
        request = self.__request_factory_multiple()
        response = csw_global_dispatch(request, self.dataset_filter_multiple)
        root = ET.fromstring(response.content)
        actual = root.find("{http://www.opengis.net/cat/csw/2.0.2}SearchResults").attrib["numberOfRecordsMatched"]
        self.assertEqual(2, int(actual))

    @staticmethod
    def dataset_filter(dataset):
        return dataset.filter(uuid__startswith="foo_uuid")

    @staticmethod
    def dataset_filter_multiple(dataset):
        return dataset.filter(Q(title="CA") | Q(title="uniquetitle"))

    @staticmethod
    def __request_factory_single(uuid):
        factory = RequestFactory()
        url = "http://localhost:8000/catalogue/csw?request=GetRecordById"
        url += f"&service=CSW&version=2.0.2&id={uuid}"
        url += "&outputschema=http%3A%2F%2Fwww.isotc211.org%2F2005%2Fgmd&elementsetname=full"
        request = factory.get(url)

        request.user = AnonymousUser()
        return request

    @staticmethod
    def __request_factory_multiple():
        factory = RequestFactory()
        url = "http://localhost:8000/catalogue/csw/?request=GetRecords&service=CSW&version=2.0.2"
        url += "&outputschema=http%3A%2F%2Fwww.isotc211.org%2F2005%2Fgmd&elementsetname=full"
        url += "&typenames=gmd:MD_Metadata"
        request = factory.get(url)
        request.user = get_user_model().objects.first()
        return request


class UUIDResolverTest(GeoNodeBaseTestSupport):
    def setUp(self):
        self.dataset = create_single_dataset(name="test_uuid_resolver_dataset")

    def tearDown(self):
        Dataset.objects.filter(name="test_uuid_resolver_dataset").delete()

    def test_uuid_resolver_existing_dataset(self):
        user = get_user_model().objects.first()
        self.dataset.set_default_permissions(owner=user)
        request = RequestFactory().get(f"http://localhost:8000/catalogue/uuid/{self.dataset.uuid}")
        request.user = user
        response = resolve_uuid(request, self.dataset.uuid)
        self.assertEqual(302, response.status_code)
        self.assertEqual(f"/catalogue/#/dataset/{self.dataset.pk}", response.headers["Location"])

    def test_uuid_resolver_non_existing_dataset(self):
        user = get_user_model().objects.first()
        self.dataset.set_default_permissions(owner=user)
        request = RequestFactory().get("http://localhost:8000/catalogue/uuid/asdfasdf")
        request.user = user
        with self.assertRaises(Http404) as context:
            resolve_uuid(request, "asdfasdf")
        self.assertTrue("No ResourceBase matches the given query." in str(context.exception))

    def test_uuid_resolver_missing_permissions(self):
        self.dataset.set_permissions(
            {"groups": {"registered-members": ["base.view_resourcebase", "base.download_resourcebase"]}}
        )
        request = RequestFactory().get(f"http://localhost:8000/catalogue/uuid/{self.dataset.uuid}")
        request.user = AnonymousUser()
        with self.assertRaises(PermissionDenied) as context:
            resolve_uuid(request, self.dataset.uuid)
        self.assertTrue("Permission Denied" in str(context.exception))


class GetRecordByIdOutputSchemasTest(GeoNodeBaseTestSupport):
    """GetRecordById answers in every output schema the catalogue advertises (Hydrata TASK-4774).

    The DIF writer puts the mapped publisher straight into XML text, so a
    list-valued ``publisher`` made every DIF request raise TypeError (HTTP 500).
    """

    CSW_URL = "http://localhost:8000/catalogue/csw?service=CSW&version=2.0.2"
    OWS_NS = "{http://www.opengis.net/ows}"

    def setUp(self):
        self.dataset = create_single_dataset(name="test_output_schemas_dataset")
        self.publisher = get_user_model().objects.create(
            username="csw_publisher", first_name="Pat", last_name="Publisher"
        )
        self.dataset.publisher = self.publisher

    def _get(self, query):
        request = RequestFactory().get(f"{self.CSW_URL}&{query}")
        # the owner (a superuser) always sees the record, whatever its permissions
        request.user = self.dataset.owner
        return csw_global_dispatch(request)

    def _advertised_output_schemas(self):
        response = self._get("request=GetCapabilities")
        self.assertEqual(200, response.status_code)
        root = ET.fromstring(response.content)
        for operation in root.iter(f"{self.OWS_NS}Operation"):
            if operation.attrib.get("name") != "GetRecordById":
                continue
            for parameter in operation.iter(f"{self.OWS_NS}Parameter"):
                if parameter.attrib.get("name") == "outputSchema":
                    return [value.text for value in parameter.iter(f"{self.OWS_NS}Value")]
        return []

    def test_get_record_by_id_answers_in_every_advertised_output_schema(self):
        schemas = self._advertised_output_schemas()
        self.assertIn("http://gcmd.gsfc.nasa.gov/Aboutus/xml/dif/", schemas)
        for schema in schemas:
            with self.subTest(outputschema=schema):
                response = self._get(
                    f"request=GetRecordById&elementsetname=full&id={self.dataset.uuid}&outputschema={quote(schema, safe='')}"
                )
                self.assertEqual(200, response.status_code)
                root = ET.fromstring(response.content)
                self.assertNotIn("ExceptionReport", root.tag)
                self.assertEqual(1, len(list(root)), f"no record returned for {schema}")

    def test_dif_publisher_is_the_publisher_name_as_text(self):
        response = self._get(
            f"request=GetRecordById&elementsetname=full&id={self.dataset.uuid}"
            "&outputschema=http%3A%2F%2Fgcmd.gsfc.nasa.gov%2FAboutus%2Fxml%2Fdif%2F"
        )
        self.assertEqual(200, response.status_code)
        root = ET.fromstring(response.content)
        publisher = root.find(".//{http://gcmd.gsfc.nasa.gov/Aboutus/xml/dif/}Dataset_Publisher")
        self.assertIsNotNone(publisher)
        self.assertEqual("Pat Publisher", publisher.text)


class CatalogueMetadataTemplateTest(GeoNodeBaseTestSupport):
    def setUp(self):
        super().setUp()
        self.thesaurus = Thesaurus.objects.create(identifier="test_thesaurus", title="Test Thesaurus")
        self.keyword = ThesaurusKeyword.objects.create(thesaurus=self.thesaurus, alt_label="test_keyword")
        self.keyword_label = ThesaurusKeywordLabel.objects.create(
            keyword=self.keyword, lang="en", label="Test Keyword Label"
        )
        self.dataset = create_single_dataset(name="test_dataset_for_template")
        self.dataset.tkeywords.add(self.keyword)
        self.dataset.save()

    def tearDown(self):
        self.dataset.delete()
        self.keyword_label.delete()
        self.keyword.delete()
        self.thesaurus.delete()
        super().tearDown()

    def test_localized_keyword_in_metadata(self):
        template = get_template("catalogue/full_metadata.xml")
        context = {"layer": self.dataset, "resource": self.dataset}
        rendered_xml = template.render(context)
        self.assertIn(self.keyword_label.label, rendered_xml)
        self.assertNotIn(self.keyword.alt_label, rendered_xml)
